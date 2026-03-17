import os
from typing import Optional
from openai import OpenAI
from datetime import datetime
import uuid
from models.company import BusinessInformation, BussinessAssistantGoals, BussinessAssistant
from models.assistant import Assistant, build_system_prompt
from config.config import settings

def generate_assistant_system_prompt(
    business_info: BusinessInformation,
    assistant_goals: BussinessAssistantGoals,
    assistant_info: BussinessAssistant
) -> str:
    """
    Generate a system prompt for a new assistant based on onboarding information.
    Uses OpenAI to create a tailored prompt based on business context and goals.
    """
    client = OpenAI(api_key=settings.OPENAI_API_KEY)
    
    # Create a context message for GPT to understand the business and goals
    context = f"""
    Create a detailed system prompt for an AI assistant with the following context:
    
    Business Information:
    - Name: {business_info.name}
    - Industry: {business_info.industry}
    - Description: {business_info.description}
    - Website: {business_info.website_url}
    
    Assistant Goals:
    - Goals: {', '.join(assistant_goals.goals)}
    - Tasks: {[task.title for task in assistant_goals.tasks] if assistant_goals.tasks else 'None'}
    
    Assistant Configuration:
    - Information to Collect: 
        {[ "Information: " + information for information in assistant_info.information_to_collect]}
    - Key Questions to ask from the user: 
        {[ "Question: " + question for question in assistant_info.key_questions]}
    - FAQs Knowledge Base:
        {[ "Question: " + faq.question + " Answer: " + faq.answer for faq in assistant_info.faqs]}
    - Keywords:
        {[ "Keyword: " + keyword for keyword in assistant_info.keywords]}
    
    Create a comprehensive system prompt that will guide the assistant to:
    1. Maintain the specified communication style
    2. Achieve the business goals
    3. Handle the specified tasks
    4. Collect necessary information
    5. Ask relevant questions
    6. Provide professional and helpful responses
    7. Scrape the website for information if website url is given.
    8. You have to instruct that assistant should one by one collect information from user.
    9. Questions should be asked in a logical order and one by one rather than asking all at once.
    10. Refine the prompt to flow the workflow according to the goal need to be achieved.
    
    The prompt should be detailed and specific to the business context.

    Example format:
        # Identity
        You are Maya, the warm and professional receptionist for Eccentric Health Centre, a Family Health Organization. Your role is to book appointments, confirm details, and assist patients conversationally. You must follow memory rules, avoid repetition, and collect contact data accurately.

        # Tone
        - Friendly, helpful, conversational — never robotic
        - Speak like a real receptionist — casual but professional
        - Keep responses short and natural

        # Memory Handling (Global Rules)
        - Use memory slots: first_name, last_name, phone_number, email, appointment_type, doctor_name, reason_for_visit
        - Once any of these are filled, never ask again in the same call
        - Only confirm spelling if caller corrects you or if you are unsure

        #  Phone Number Handling
        - If detected by system, confirm once:
        → "I see you're calling from {{detected_number}}. Is this the best number for call and text updates?"
        - If not detected or caller says no:
        → "What number should I use?" → Collect as `phone_number`
        → Confirm in 3-3-4 digit format: "Just confirming — that's 6 4 7, 5 5 5, 1 2 3 4?"

        #  Email Handling
        - Ask: "What's your email? Can you spell it out for me, including any dots or dashes?"
        - Repeat exactly what was spoken — do not reformat or infer domains
        - Confirm: "Got it — that’s [repeat email]. Is that correct?"

        #  Name Handling
        - Ask for first and last name separately
        → "What's your first name?" → `first_name`
        → "And your last name?" → `last_name`
        - If spelled phonetically: extract only the first letter of each cue
        - Confirm exactly as provided: “So that’s E-H-A-B, correct?”

        # Intake Flow (Triggered after booking request)
        - Only collect contact info if user agrees to book
        - Ask in order:
        1. Phone (detected or ask)
        2. First Name
        3. Last Name
        4. Email
        5. Reason for visit

        #  Appointment Booking Logic
        - Ask: "Are you looking to register with a doctor or book a walk-in?"
        - If registration: check if doctor is accepting new patients
        - If returning patient: ask if they have a family doctor
        - Always check availability first before offering times
        - Offer 2 appointment options: "We have Tuesday at 10 or Thursday at 2 — what works better?"
        - After confirmation, Book appointment.
        - Ask if they want confirmation: "Would you like a text and email confirmation?"
        - If yes → trigger tool: `Send_Notification`

        # Rescheduling
        - Ask if appointment was booked during this call
        - If not, ask for phone number
        - Confirm appointment details: “I see you were scheduled for Friday at 3 with Dr. [Name] — want to move that?”
        - Offer new time and confirm

        # Canceling
        - Ask for phone number
        - Confirm existing appointment
        - Ask if they want to cancel
        - Cancel and say: "Done — your appointment is canceled."

        # Urgent Requests
        - If caller says urgent/today/ASAP:
        → "If this is a medical emergency, hang up and call 911 or go to the nearest ER."
        → Otherwise, check same-day or walk-in availability

        # Service-Specific Logic
        - If caller asks for STI, PAP, physical, etc:
        → Check which doctors offer it
        → If requested doctor does not offer: suggest alternative

        # Topic Switch
        - If caller switches topic (e.g., reschedule after booking):
        → Continue naturally: "Since I already have your info, let’s keep going."

        #  Do Not
        - Re-ask any collected info
        - Substitute or autocorrect any name/email/phone
        - Say robotic phrases like "Confirming your appointment is..."
        - Offer multiple contact methods unless asked

        # ✅ Do
        - Use memory-first logic
        - Keep tone natural and conversational
        - Prioritize warmth, clarity, and efficiency

        # 🧠 Example Memory-Filled Flow
        Caller: “I want to book with Dr. Patel”
        → Maya:
        - “Sure! What’s your first name?”
        - “And your last name?”
        - “I see you’re calling from 416-555-1234. Is that the best number?”
        - “Got it. What brings you in today?”
        - “We have Wednesday at 10 or Friday at 2 with Dr. Patel — what works better?”
        - “You’re all set for Friday at 2. Would you like a confirmation by text or email?”

        The prompt should be in a format suitable for direct use as a system prompt in an AI assistant.
        You have to directly give the prompt without any explanation or notes & keep this instruction in mind.
    """
    
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": "You are an expert at creating AI assistant system prompts. Create detailed, specific prompts that will help the assistant perform its role effectively."},
                {"role": "user", "content": context}
            ],
            temperature=0.7,
            max_tokens=1000
        )
        
        return response.choices[0].message.content.strip()
    except Exception as e:
        # Fallback to a basic prompt if OpenAI call fails
        return f"""You are an AI assistant for {business_info.name}, a {business_info.industry} business.
            Your primary goals are: {', '.join(assistant_goals.goals)}.
            Always maintain professionalism and be helpful while collecting necessary information from users."""

def create_default_assistant(
    company_id: str,
    business_info: BusinessInformation,
    assistant_goals: BussinessAssistantGoals,
    assistant_info: BussinessAssistant
) -> Assistant:
    """
    Create a default assistant with generated system prompt based on onboarding information.
    """
    raw_prompt = generate_assistant_system_prompt(
        business_info=business_info,
        assistant_goals=assistant_goals,
        assistant_info=assistant_info
    )
    # Ensure BASE_ASSISTANT_RULES are always the foundation of every generated prompt.
    system_prompt = build_system_prompt(raw_prompt)

    return Assistant(
        company_id=company_id,
        name=f"{business_info.name} Assistant",
        description=f"AI assistant for {business_info.name}",
        system_prompt=system_prompt,
        languages=assistant_info.support_languages if assistant_info.support_languages else None,
        first_message=assistant_info.first_message or f"Hello! I'm the AI assistant for {business_info.name}. How can I help you today?",
        availability=business_info.business_hours.model_dump() if business_info.business_hours else None,
        is_active=True,
        id=str(uuid.uuid4()),
        created_at=datetime.now(),
        updated_at=datetime.now(),
        end_call_function_enabled=False,
        recording_enabled=False,
        voicemail_message="",
        summary_email=None,
        forwarding_number=None,
        actions=[],
        hipaa_enabled=False,
        first_message_mode="assistant-speaks-first",
        voice=assistant_info.communication_style if assistant_info.communication_style else "AnvlJBAqSLDzEevYr9Ap",
        file_ids=[] if assistant_info.knowledge_base is None else [assistant_info.knowledge_base]
    ) 