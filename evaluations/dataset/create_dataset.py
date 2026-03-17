
"""
Script to upload assistant prompt generation dataset to LangSmith.
Reads langsmith_dataset_assistant_prompts.csv and uploads with inputs + expected_output.
"""

import os
import sys
import csv
from pathlib import Path
from langsmith import Client

# Add project root for config import
project_root = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(project_root))

from config.config import settings

os.environ["LANGCHAIN_API_KEY"] = settings.LANGCHAIN_API_KEY

OUTPUT_COLUMN = "expected_output"


def main():
    script_dir = Path(__file__).resolve().parent
    csv_path = script_dir / "langsmith_dataset_assistant_prompts.csv"

    if not csv_path.exists():
        raise FileNotFoundError(f"CSV not found: {csv_path}")

    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        all_columns = list(reader.fieldnames or [])

    if not all_columns:
        raise ValueError("CSV has no headers.")

    if OUTPUT_COLUMN in all_columns:
        input_keys = [c for c in all_columns if c != OUTPUT_COLUMN]
        output_keys = [OUTPUT_COLUMN]
    else:
        input_keys = all_columns
        output_keys = []

    print(f"Input columns: {input_keys}")
    print(f"Output columns: {output_keys}")

    client = Client()
    dataset = client.upload_csv(
        csv_file=str(csv_path),
        input_keys=input_keys,
        output_keys=output_keys,
        name="assistant-prompt-generation",
        description="Dataset for evaluating generate_assistant_system_prompt(). Includes expected outputs for reference.",
    )

    print("\nDataset uploaded successfully!")
    print(f"Name: {dataset.name}")
    print(f"ID: {dataset.id}")
    print(f"View: https://smith.langchain.com/o/default/datasets/{dataset.id}")


if __name__ == "__main__":
    main()