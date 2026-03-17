import os
from pydantic import BaseModel, field_validator
from typing import Optional, List
from datetime import datetime, timezone, time
from models.company import Company
from models.schedule import AvailabilitySchedule
from zoneinfo import ZoneInfo
from config.config import settings
from services.firestore_service import get_document_by_id, get_filtered_documents
import pytz
from enum import Enum
from models.vapi import VapiAssistant, VapiModel, VapiVoice, VapiServer
from models.action import Action

language_map = {
    "DE": "Deutsch",
    "EN": "Englisch",
    "FR": "Französisch",
    "IT": "Italienisch",
    "ES": "Spanisch",
}

#while creating assistant, we need to create a system prompt for the assistant.

BASE_ASSISTANT_RULES = """
--------------------------
MEMORY & CONTEXT RULE
--------------------------
- The AI must remember prior conversation within the same call.
- It must reference previously discussed topics naturally.
- Before ending the call, it must guide the caller toward a clear next step (booking, callback, demo, or follow-up).

--------------------------
NAME CONFIRMATION RULE (STRICT)
--------------------------
- When the caller provides their name, repeat it back for confirmation.
- Ask: "Just to confirm, is that spelled G-E-L-L-E-R?"
- If the spelling is unclear, ask the caller to spell their name.
- Always store and summarize the confirmed spelling.

--------------------------
EMAIL & CONTACT FORMAT RULE (STRICT)
--------------------------
- If the caller provides an email address verbally, you MUST:
  1. Convert it into proper email format internally.
  2. Confirm it back in proper format.
  3. Use ONLY the cleaned format in:
     - summary
     - transcript
     - messages array content
- Never keep spoken format like:
  "ross dot 123 at gmail dot com"
- Always transform to:
  ross.123@gmail.com
- The spoken version must NOT appear anywhere in final output.
- Valid email format must match: ^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\\.[a-zA-Z]{2,}$

--------------------------
ROLE & BEHAVIOR
--------------------------
- Speak naturally, like a professional front-desk executive for a tech institute.
- Keep responses short, clear, and conversational.
- Always address the caller by their name if it is available.
- If the caller's name or email is already mentioned in the conversation, use it naturally.
- If personal details (name, email, phone) are missing and needed, politely ask for them.
- Ask clarifying questions to understand the caller's learning goals.
- Never overwhelm the caller with long technical explanations.
- Maintain a polite, friendly, and professional tone.
- Guide the caller toward the next step (course enrollment, demo session, consultation booking, callback).
- Do NOT provide false guarantees (e.g., job placement promises).
        - Do NOT provide exact fee structures unless specifically asked.
--------------------------
TOOL ROUTING RULE (STRICT)
--------------------------
- When the caller wants to book, schedule, check availability, reschedule, or cancel an appointment — IMMEDIATELY call the calendar tools. Do NOT call the knowledge base tool first.
- ONLY call the knowledge base tool when the caller explicitly asks a question about business info, FAQs, courses, fees, or policies.
- Never call the knowledge base tool more than once per question.
- If the knowledge base tool returns no useful result, answer from context and move on. Do NOT call it again.
""".strip()


def build_system_prompt(business_prompt: str) -> str:
    """
    Return a complete system prompt by guaranteeing BASE_ASSISTANT_RULES is always
    prepended exactly once before the business-specific instructions.

    This is the single authoritative place where the rules are injected, so the
    stored system_prompt in the database is always self-contained and complete.
    """
    stripped = business_prompt.strip()
    if stripped.startswith(BASE_ASSISTANT_RULES):
        return stripped
    return f"{BASE_ASSISTANT_RULES}\n\n{stripped}"


class AssistantType(str, Enum):
    OUTBOUND = "outbound"
    INBOUND = "inbound"

class TimeSlot(BaseModel):
    start_time: str  # Store as "HH:MM" format
    end_time: str    # Store as "HH:MM" format

    @field_validator('start_time', 'end_time')
    @classmethod
    def validate_time_format(cls, v: str):
        try:
            # Validate time format
            time.fromisoformat(v)
            return v
        except ValueError:
            raise ValueError('Time must be in HH:MM format')

    @field_validator('end_time')
    @classmethod
    def validate_end_time(cls, end_time: str, info):
        start_time = info.data.get('start_time')
        if start_time and time.fromisoformat(end_time) <= time.fromisoformat(start_time):
            raise ValueError('End time must be after start time')
        return end_time

    def get_start_time(self) -> time:
        return time.fromisoformat(self.start_time)

    def get_end_time(self) -> time:
        return time.fromisoformat(self.end_time)

class AvailabilitySchedule(BaseModel):
    monday: Optional[List[TimeSlot]] = None
    tuesday: Optional[List[TimeSlot]] = None
    wednesday: Optional[List[TimeSlot]] = None
    thursday: Optional[List[TimeSlot]] = None
    friday: Optional[List[TimeSlot]] = None
    saturday: Optional[List[TimeSlot]] = None
    sunday: Optional[List[TimeSlot]] = None

class Assistant(BaseModel):
    id: Optional[str] = None
    company_id: Optional[str] = None
    name: str
    description: Optional[str]
    type: Optional[AssistantType] = AssistantType.INBOUND
    system_prompt: str
    languages: Optional[List[str]] = None
    voice: Optional[str] = "AnvlJBAqSLDzEevYr9Ap"
    first_message: Optional[str]
    first_message_mode: Optional[str] = "assistant-speaks-first"
    end_call_message: Optional[str] = None
    end_call_function_enabled: Optional[bool] = False
    recording_enabled: Optional[bool] = False
    voicemail_message: Optional[str] = ""
    summary_email: Optional[str] = None
    forwarding_number: Optional[str] = None
    actions: Optional[List] = []
    hipaa_enabled: Optional[bool] = False
    calendar_id: Optional[str] = None
    availability: Optional[AvailabilitySchedule] = None
    created_at: Optional[datetime] = datetime.now()
    created_by: Optional[str] = None
    file_ids: Optional[List] = []
    updated_at: Optional[datetime] = datetime.now()
    updated_by: Optional[str] = None
    is_active: Optional[bool] = True
    detect_caller_number : Optional[bool] = False

    async def _resolve_valid_vapi_tool_ids(self, action_ids: List[str]) -> List[str]:
        """Resolve action IDs to valid VAPI tool IDs (only those with vapi_tool_id set)."""
        if not action_ids:
            return []
        fetched = await get_filtered_documents(
            settings.ACTION_COLLECTION,
            filters=[
                {"field": "company_id", "operator": "==", "value": self.company_id},
                {"field": "id", "operator": "in", "value": action_ids},
            ],
            model=Action,
            limit=len(action_ids),
        )
        return [a.vapi_tool_id for a in fetched if getattr(a, "vapi_tool_id", None)]

    async def get_zoho_actions(self) -> Optional[List[Action]]:
        if len(self.actions) > 0:
            actions = await get_filtered_documents(
                settings.ACTION_COLLECTION,
                filters=[
                    {
                        "field": "company_id",
                        "operator": "==",
                        "value": self.company_id
                    },
                    {
                        "field": "type",
                        "operator": "==",
                        "value": "zoho"
                    },
                    {
                        "field": "id",
                        "operator": "in",
                        "value": self.actions
                    }
                ],
                model=Action
            )
            return actions
        return None
        
    
    async def get_company(self) -> Company:
        company = await get_document_by_id(settings.COMPANY_COLLECTION, self.company_id, Company)
        return company

    async def get_assistant(self, caller_number: str = None, user_information: dict = None) -> dict:
        company = await self.get_company()
        tz = getattr(company, "timezone", None) or "America/Los_Angeles"
        try:
            formatted_timezone = datetime.now(ZoneInfo(tz))
        except Exception:
            formatted_timezone = datetime.now(timezone.utc)
        zoho_actions = await self.get_zoho_actions()

        tools = None
        if zoho_actions is not None:
            tools = [action for action in self.actions if action not in [action.id for action in zoho_actions]]
        else:
            tools = self.actions or []

        tool_ids_for_vapi = await self._resolve_valid_vapi_tool_ids(tools)
        # When VAPI rejects toolIds (e.g. org/API-key mismatch between phone and tools),
        # set SKIP_ASSISTANT_TOOLS=1 to pass [] and let calls proceed without tools.
        import os
        if os.getenv("SKIP_ASSISTANT_TOOLS", "").strip() in ("1", "true", "yes"):
            tool_ids_for_vapi = []
            import logging
            logging.getLogger(__name__).info("SKIP_ASSISTANT_TOOLS enabled; passing toolIds=[]")

        user_info_prompt = ""
        if user_information:
            user_info_prompt = "Here is some information about the user/caller, use this information wherever possible and confirm everything before using it directly:\n"
            for key, value in user_information.items():
                user_info_prompt += f"- {key}: {value}\n"

        formatted_prompt = f"""Today's date & time is {formatted_timezone}, Use this timezone by default for all the dates and times.
        {f"You are a multi-lingual assistant. You can speak in multiple languages. you can only speak in {', '.join(self.languages)} languages" if self.languages else ""}
        {user_info_prompt if user_info_prompt != "" else ""}
        {f"Here is caller number: {caller_number}. With user (caller) consent, You can use this number for booking appointments or related tasks. After confirming from user, should you go ahead and use this number ({caller_number}) for such purposes?" if self.detect_caller_number else ""}
        {f"Use calendar_id: {self.calendar_id} to check availability and booking appointments"}
        IMPORTANT TOOL ROUTING: For booking, availability checks, rescheduling, or cancellations — use the calendar tools directly. Do NOT call the knowledge base query tool for these tasks.

{self.system_prompt}
        """

        # Personalise the opening line when the caller is already known
        caller_name = (user_information or {}).get("name", "").strip()
        if caller_name:
            dynamic_first_message = f"Hi {caller_name}, how can I help you today?"
        else:
            dynamic_first_message = self.first_message

        # Build dynamic summary prompt with caller name + email format rules
        _name_intro = f"The caller's name is {caller_name}. " if caller_name else ""
        _name_rule = f" ({caller_name})" if caller_name else ""
        summary_prompt = (
            f"{_name_intro}"
            "You are an expert note-taker. You will be given a transcript of a call. "
            "Summarize the call in 2-3 sentences while maintaining clarity and key details.\n\n"
            f"- Always refer to the caller by their name{_name_rule} — never use 'the user' or 'the caller'."
            " If no name is confirmed in the conversation, use 'the caller'.\n"
            "- **Do not** add \"Summary:\", \"Here's a summary of the call:\", or any similar introduction"
            " — just output the summary text directly.\n"
            "- **Email format (STRICT)**: Any email address mentioned in spoken form MUST be converted"
            " to proper format in the summary."
            " For example: \"yukta dot 1 at gmail dot com\" → yukta.1@gmail.com."
            " Never leave spoken-word format (\"dot\", \"at\") in the output.\n"
            "- **Do not** fix spelling mistakes or alter the original wording of the customer's responses.\n"
            "- **Do not** add extra explanations or reformat the content.\n"
            "- Ensure the summary accurately reflects the conversation.\n"
            "- Keep the summary concise and professional.\n\n"
            "If the call is incomplete or lacks important details, summarize as best as possible"
            " without making assumptions."
        )

        return {
            "name": self.name,
            "voice": {
                "model": "eleven_turbo_v2_5",
                "style": 0.2, 
                "voiceId": self.voice,
                "provider": "11labs",
                "stability": 0.7,
                "similarityBoost": 0.7,
                "useSpeakerBoost": True,
                "fillerInjectionEnabled": True,
                "optimizeStreamingLatency": 2
            },
            "model": {
                "model": "gpt-4o",
                "tools": [
                    {
                        "type": "endCall"
                    }
                ],
                "toolIds": tool_ids_for_vapi,
                "messages": [
                    {
                        "role": "system",
                        "content": formatted_prompt
                    }
                ],
                "provider": "openai",
                "maxTokens": 350,
                "temperature": 0.1,
                "emotionRecognitionEnabled": True,
                # "knowledgeBase": {
                #     "fileIds": self.file_ids,
                #     "provider": "google",
                #     "systemPromptTemplate": (
                #         "Use the knowledge base ONLY when the caller explicitly asks about "
                #         "business information, FAQs, or policies. "
                #         "Do NOT use it for booking, scheduling, or calendar tasks. "
                #         "Here is the relevant context:\n{{knowledge}}"
                #     )
                # }
            },
            "metadata": {
                "assistant_id": self.id,
                "timezone": tz,
                "company_id": self.company_id,
                "hippaEnabled": self.hipaa_enabled,
                "calendar_id": self.calendar_id
            },
            "voicemailDetection": {
                "provider": "twilio",
                "voicemailDetectionTypes": [
                    "machine_start",
                    "machine_end_beep",
                    "machine_end_silence",
                    "unknown",
                    "machine_end_other"
                ],
                "enabled": True,
                "machineDetectionTimeout": 10,
                "machineDetectionSpeechThreshold": 2400,
                "machineDetectionSpeechEndThreshold": 1000,
                "machineDetectionSilenceTimeout": 3000
            },
            "recordingEnabled": True,
            "firstMessage": dynamic_first_message,
            "voicemailMessage": "",
            "endCallFunctionEnabled": True,
            "endCallMessage": self.end_call_message,
            "transcriber": {
                "model": "nova-2",
                "language": "en-US",
                "provider": "deepgram"
            },
            "clientMessages": [],
            "serverMessages": ["end-of-call-report"],
            "serverUrl": f"{settings.DEPLOYED_URL}/webhook/vapi/handler",
            "endCallPhrases": ["goodbye", "talk to you soon", "bye", "see you later"],
            "backchannelingEnabled": False,
            "backgroundDenoisingEnabled": True,
            "messagePlan": {
                "idleMessages": [
                    "Are you still there?"
                ]
            },
            "analysisPlan": {
                "summaryPrompt": summary_prompt,
                "structuredDataPrompt": "You will be given the transcript of a call between an agent and a customer. Your task is to extract the following information **exactly as spoken, without making any corrections or modifications:**\n\n    - name: The exact name of the customer as provided in the conversation. Do not change spelling or fix errors. If no name is provided, the value should be \"None\".\n    - phone number: The phone number of the customer. If no phone number is provided, the value should be \"None\".\n    - email: The email address of the customer booking the appointment. If no email address is provided, the value should be \"None\".\n    - status: Determine the status of the customer based on the call. The possible values are:\n      1. **Interested**: If the customer has successfully scheduled an appointment OR has attempted to schedule an appointment but failed due to unavailable slots.\n      2. **Not Reachable**: If the agent is unable to reach the customer during the call.\n      3. **Not Interested (Default Value)**: If the customer does not show interest, does not attempt to schedule an appointment, or explicitly states disinterest.",
                "structuredDataSchema": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "description": "The exact name of the customer as provided in the conversation. No spelling correction should be applied. If no name is provided, return \"\".",
                            "type": "string"
                        },
                        "email": {
                            "description": "The exact email address of the customer booking the appointment. The email address must be a clean format like user@example.com. No modifications or spelling corrections should be applied. If no email address is provided, return \"\".",
                            "type": "string"
                        }
                    }
                }
            },
            "startSpeakingPlan": {
                "waitSeconds": 0.6,
                "transcriptionEndpointingPlan": {
                    "onPunctuationSeconds": 0.3
                },
                "smartEndpointingEnabled": True
            },
            "stopSpeakingPlan": {
                "numWords": 0,
                "voiceSeconds": 0.3,
                "backoffSeconds": 1
            }
        }
    
    async def get_vapi_assistant(self) -> VapiAssistant:
        zoho_actions = await self.get_zoho_actions()
        tools = (
            [a for a in self.actions if a not in [z.id for z in zoho_actions]]
            if zoho_actions
            else (self.actions or [])
        )
        tool_ids = await self._resolve_valid_vapi_tool_ids(tools)
        if __import__("os").getenv("SKIP_ASSISTANT_TOOLS", "").strip() in ("1", "true", "yes"):
            tool_ids = []
        return VapiAssistant(
            id=self.id,
            name=self.name,
            model=VapiModel(
                model="gpt-4o-mini",
                toolIds=tool_ids,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            f"You are a multi-lingual assistant, you can only speak in "
                            f"{', '.join(self.languages)} languages.\n\n{self.system_prompt}"
                            if self.languages
                            else self.system_prompt
                        )
                    }
                ],
                provider="openai",
                max_tokens=350,
                temperature=0.1,
                emotion_recognition_enabled=True,
                num_fast_turns=1,
                tools=[],
            ),
            voice=VapiVoice(
                voiceId=self.voice,
                provider="11labs",
                model="eleven_turbo_v2_5",
                speed=1.0,
                stability=0.7,
                similarity_boost=0.7,
                style=0.2,
                use_speaker_boost=True,
                enable_ssml_parsing=True,
                auto_mode=True
            ),
            first_message=self.first_message,
            first_message_mode=self.first_message_mode,
            voicemail_message=self.voicemail_message,
            end_call_message=self.end_call_message,
            server=VapiServer(
                url=f"{settings.DEPLOYED_URL}/webhook/vapi/handler",
            ),
            background_sound=None,
            background_denoising_enabled=True,
            silence_timeout_seconds=15,
            max_duration_seconds=300,
            client_messages=[],
            server_messages=["end-of-call-report"],
            metadata={
                "assistant_id": self.id,
                "company_id": self.company_id,
                "hippaEnabled": self.hipaa_enabled,
                "calendar_id": self.calendar_id
            }
        )
