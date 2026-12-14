import time

from google import genai

from config.settings import settings

# Gemini answers 503 ("model is experiencing high demand") or 429 (rate
# limit) for short periods; retry those instead of failing the whole step.
TRANSIENT = ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "overloaded", "high demand", "deadline")
RETRY_DELAYS = (2, 5, 10)


class GeminiClient:
    def __init__(self):
        if not settings.gemini_api_key:
            raise RuntimeError('GEMINI_API_KEY is not configured')
        self.client = genai.Client(api_key=settings.gemini_api_key)
        self.model = settings.gemini_model

    def generate(self, prompt, sleep=time.sleep):
        for attempt in range(len(RETRY_DELAYS) + 1):
            try:
                return (self.client.models.generate_content(model=self.model, contents=prompt).text or '').strip()
            except Exception as e:  # noqa: BLE001 - re-raised when not transient or out of retries
                if attempt == len(RETRY_DELAYS) or not any(t.lower() in str(e).lower() for t in TRANSIENT):
                    raise
                sleep(RETRY_DELAYS[attempt])
