"""Parse JSON returned by the AI model (often wrapped in ```json fences)."""

import json
import re


def parse_json_object(raw):
    """
    Return the JSON object contained in an AI response.

    Accepts bare JSON, JSON inside ```json fences, or JSON surrounded by
    extra text. Raises ValueError with the raw response when no valid
    JSON object can be found.
    """
    if raw is None:
        raise ValueError("AI returned None")

    raw = str(raw).strip()
    if not raw:
        raise ValueError("AI returned an empty response")

    cleaned = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end <= start:
            raise ValueError(f"AI did not return JSON.\n\nRaw response:\n{raw}")
        try:
            data = json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError as e:
            raise ValueError(
                f"AI returned invalid JSON.\n\nRaw response:\n{raw}\n\nJSON error: {e}"
            )

    if not isinstance(data, dict):
        raise ValueError(f"AI response is not a JSON object:\n{data}")

    return data
