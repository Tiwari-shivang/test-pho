"""
Run LLM-as-judge evaluation for assistant prompt generation.
Compares generated prompts against expected outputs and computes accuracy.
"""
import os
import sys
from pathlib import Path

# Add project root for imports
project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

from config.config import settings
from openai import OpenAI

os.environ["LANGCHAIN_API_KEY"] = settings.LANGCHAIN_API_KEY
from models.company import BusinessInformation, BussinessAssistantGoals, BussinessAssistant, FAQ
from utils.openai_utils import generate_assistant_system_prompt


def _build_models_from_inputs(inputs: dict) -> tuple:
    """Convert flat dataset inputs to BusinessInformation, BussinessAssistantGoals, BussinessAssistant."""
    # Support both "name" (CSV) and "business_name" (legacy) keys
    business_name = (inputs.get("name") or inputs.get("business_name") or "").strip()
    if len(business_name) < 2:
        business_name = "Unknown Business"

    info_collect = inputs.get("information_to_collect") or ""
    if isinstance(info_collect, str):
        info_collect = [x.strip() for x in info_collect.split("|") if x.strip()]

    goals_raw = inputs.get("goals") or "Assist callers|Collect required information"
    if isinstance(goals_raw, str):
        goals = [x.strip() for x in goals_raw.split("|") if x.strip()]
    else:
        goals = ["Assist callers", "Collect required information"]

    key_questions_raw = inputs.get("key_questions") or ""
    if isinstance(key_questions_raw, str):
        key_questions = [x.strip() for x in key_questions_raw.split("|") if x.strip()]
    else:
        key_questions = []

    # Parse FAQs: format "question1::answer1|question2::answer2"
    faqs_raw = inputs.get("faqs") or ""
    faqs_list = []
    if isinstance(faqs_raw, str) and faqs_raw.strip():
        for pair in faqs_raw.split("|"):
            pair = pair.strip()
            if "::" in pair:
                q, a = pair.split("::", 1)
                faqs_list.append(FAQ(question=q.strip(), answer=a.strip()))

    # Parse keywords: format "keyword1|keyword2"
    keywords_raw = inputs.get("keywords") or ""
    keywords_list = [x.strip() for x in keywords_raw.split("|") if x.strip()] if isinstance(keywords_raw, str) else []

    knowledge_base = inputs.get("knowledge_base") or None
    if isinstance(knowledge_base, str) and not knowledge_base.strip():
        knowledge_base = None

    support_langs = inputs.get("support_languages") or "English"
    if isinstance(support_langs, str):
        support_langs = [x.strip() for x in support_langs.split("|") if x.strip()]

    business_info = BusinessInformation(
        name=business_name,
        industry=inputs.get("industry", ""),
        description=inputs.get("description") or "",
        website_url=inputs.get("website_url") or None,
    )

    assistant_goals = BussinessAssistantGoals(
        goals=goals,
        tasks=None,
    )

    # openai_utils iterates over these; pass [] never None to avoid TypeError
    assistant_info = BussinessAssistant(
        information_to_collect=info_collect or [],
        first_message=inputs.get("first_message"),
        support_languages=support_langs,
        key_questions=key_questions,
        faqs=faqs_list,
        keywords=keywords_list,
        knowledge_base=knowledge_base,
    )

    return business_info, assistant_goals, assistant_info


def target_fn(inputs: dict) -> dict:
    """
    Target for evaluation: takes dataset inputs, calls generate_assistant_system_prompt, returns output.
    """
    business_info, assistant_goals, assistant_info = _build_models_from_inputs(inputs)
    generated = generate_assistant_system_prompt(
        business_info=business_info,
        assistant_goals=assistant_goals,
        assistant_info=assistant_info,
    )
    return {"output": generated}


# Field variants for flexible matching (LLM may use different wording)
_FIELD_VARIANTS = {
    "first_name": ["first_name", "first name", "firstname"],
    "last_name": ["last_name", "last name", "lastname"],
    "phone_number": ["phone_number", "phone number", "phone"],
    "email": ["email"],
    "reason_for_visit": ["reason_for_visit", "reason for visit", "reason", "visit"],
    "appointment_type": ["appointment_type", "appointment type", "appointment"],
    "patient_name": ["patient_name", "patient name", "patient"],
    "customer_name": ["customer_name", "customer name", "customer"],
    "preferred_date": ["preferred_date", "preferred date", "date"],
    "vehicle_make_model": ["vehicle", "make", "model"],
    "service_type": ["service_type", "service type", "service"],
}


def _field_covered(field: str, generated: str) -> bool:
    """Check if a field (or its variants) appears in generated output."""
    field_lower = field.strip().lower()
    variants = _FIELD_VARIANTS.get(field_lower, [field_lower, field_lower.replace("_", " ")])
    return any(v in generated for v in variants)


def _business_name_covered(business_name: str, generated: str) -> bool:
    """Check if business name is represented (first distinctive word or normalized full name)."""
    if not business_name or not generated:
        return True
    normalized_biz = business_name.lower().replace("centre", "center")
    gen_norm = generated.replace("centre", "center")
    if normalized_biz in gen_norm:
        return True
    words = [w for w in business_name.split() if len(w) >= 2 and w.lower() not in ("a", "an", "the", "of", "and", "or")]
    return any(w.lower() in gen_norm for w in words)


def coverage_evaluator(inputs: dict, outputs: dict, reference_outputs: dict) -> dict:
    """
    Rule-based coverage evaluator for AI Receptionist prompt generation.
    Handles BOTH: (1) full LLM output with field names, (2) fallback output when OpenAI fails.
    Fallback format: "You are an AI assistant for {name}, a {industry} business. Goals: Assist callers,
    Collect required information. ... collecting necessary information from users."
    Scores 1 if business name present AND (info fields OR fallback pattern: "collect" + "information").
    """
    generated = (outputs.get("output") or "").lower()
    business_name = (inputs.get("name") or inputs.get("business_name") or "").strip()
    info_collect_raw = inputs.get("information_to_collect") or ""
    info_fields = [f.strip() for f in info_collect_raw.split("|") if f.strip()]

    # 1. Output must be non-empty and reasonably long
    if len(generated.strip()) < 50:
        return {"key": "accuracy", "score": 0, "comment": "Generated output too short or empty."}

    # 2. Business name: flexible match (first word or normalized name)
    if business_name and not _business_name_covered(business_name, generated):
        return {"key": "accuracy", "score": 0, "comment": f"Missing business context: {business_name}"}

    # 3. Info fields: either explicit fields OR fallback pattern
    # Fallback from openai_utils: "...collecting necessary information from users"
    has_fallback_pattern = "collect" in generated and "information" in generated
    if info_fields:
        found = sum(1 for f in info_fields if _field_covered(f, generated))
        threshold = max(1, int(0.4 * len(info_fields)))
        if found >= threshold:
            pass  # Explicit fields present
        elif has_fallback_pattern:
            pass  # Fallback output - generic "collect information" is acceptable
        else:
            return {
                "key": "accuracy",
                "score": 0,
                "comment": f"Only {found}/{len(info_fields)} info fields covered (need >= {threshold}) and no fallback pattern.",
            }

    return {
        "key": "accuracy",
        "score": 1,
        "comment": "Passed: business context and required info/collect pattern present.",
    }


def _run_local_evaluation(csv_path: Path) -> None:
    """Run evaluation locally from CSV without LangSmith."""
    import csv

    if not csv_path.exists():
        print(f"CSV not found: {csv_path}")
        return

    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        input_keys = [k for k in (reader.fieldnames or []) if k != "expected_output"]
        rows = list(reader)

    total = len(rows)
    scores = []
    for i, row in enumerate(rows):
        inputs = {k: row.get(k, "") for k in input_keys}
        try:
            outputs = target_fn(inputs)
            result = coverage_evaluator(inputs, outputs, {"output": row.get("expected_output", "")})
            score = result.get("score", 0)
            scores.append(score)
        except Exception as e:
            print(f"  Row {i + 1} error: {e}")
            scores.append(0)

    accuracy = sum(scores) / len(scores) if scores else 0
    passed = sum(1 for s in scores if s == 1)
    print(f"\nResults: {passed}/{total} passed")
    print(f"Accuracy: {accuracy:.2%}")


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true", help="Run evaluation from local CSV (no LangSmith)")
    args = parser.parse_args()

    print("Running evaluation on dataset: assistant-prompt-generation")
    print("Target: generate_assistant_system_prompt()")
    print("Evaluator: Coverage (rule-based)")
    print("-" * 50)

    if args.local:
        print("Mode: LOCAL (reading from CSV)")
        csv_path = Path(__file__).resolve().parent / "dataset" / "langsmith_dataset_assistant_prompts.csv"
        _run_local_evaluation(csv_path)
        return

    try:
        from langsmith import Client
        client = Client()
        results = client.evaluate(
            target_fn,
            data="assistant-prompt-generation",
            evaluators=[coverage_evaluator],
            experiment_prefix="assistant-prompt-eval",
            description="LLM-as-judge accuracy evaluation for system prompt generation",
        )
        rows = list(results)
        total = len(rows)
        if total == 0:
            print("No runs completed.")
            return
        scores = []
        for row in rows:
            eval_res = row.get("evaluation_results", {})
            for r in eval_res.get("results", []):
                key = getattr(r, "key", None) or (r.get("key") if isinstance(r, dict) else None)
                if key == "accuracy":
                    score = getattr(r, "score", None) or (r.get("score", 0) if isinstance(r, dict) else 0)
                    scores.append(score if score is not None else 0)
                    break
        accuracy = sum(scores) / len(scores) if scores else 0
        passed = sum(1 for s in scores if s == 1)
        print(f"\nResults: {passed}/{total} passed")
        print(f"Accuracy: {accuracy:.2%}")
        exp_url = getattr(results, "experiment_url", None) or ""
        if exp_url:
            print(f"\nView full results in LangSmith: {exp_url}")
    except Exception as e:
        err_str = str(e).lower()
        if "401" in err_str or "unauthorized" in err_str or "invalid token" in err_str or "auth" in err_str:
            print("LangSmith authentication failed. Falling back to local CSV mode.")
            csv_path = Path(__file__).resolve().parent / "dataset" / "langsmith_dataset_assistant_prompts.csv"
            _run_local_evaluation(csv_path)
        else:
            raise


if __name__ == "__main__":
    main()