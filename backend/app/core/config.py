import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).parent.parent.parent
load_dotenv(ROOT_DIR / '.env')

class Settings:
    BRAND_NAME: str = "The Hindu"
    WHITELABEL_AGENT_DISPLAY_NAME: str = "The Hindu AI Sales Agent"
    PROJECT_NAME: str = "The Hindu Sales Intelligence API"
    SECRET_KEY: str = os.environ.get(
        "SECRET_KEY", "hindu-secret-key-change-in-production"
    )
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(
        os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "30")
    )
    REFRESH_TOKEN_EXPIRE_DAYS: int = int(
        os.environ.get("REFRESH_TOKEN_EXPIRE_DAYS", "7")
    )
    MONGO_URL: str = os.environ.get('MONGO_URL', '')
    DB_NAME: str = os.environ.get('DB_NAME', 'hindu_db')
    OPENAI_API_KEY: str = os.environ.get('OPENAI_API_KEY') or os.environ.get('EMERGENT_LLM_KEY', '')
    OPENAI_MODEL: str = os.environ.get('OPENAI_MODEL', 'gpt-4o').strip() or 'gpt-4o'
    GROQ_API_KEY_1: str = os.environ.get('GROQ_API_KEY_1', '').strip()
    GROQ_API_KEY_2: str = os.environ.get('GROQ_API_KEY_2', '').strip()
    GROQ_API_KEY_3: str = os.environ.get('GROQ_API_KEY_3', '').strip()
    GROQ_MODEL: str = os.environ.get('GROQ_MODEL', 'llama-3.3-70b-versatile').strip() or 'llama-3.3-70b-versatile'
    GROQ_BASE_URL: str = os.environ.get('GROQ_BASE_URL', 'https://api.groq.com/openai/v1').strip() or 'https://api.groq.com/openai/v1'
    FUTWORK_WEBHOOK_SECRET: str = os.environ.get("FUTWORK_WEBHOOK_SECRET", "").strip()
    FUTWORK_API_KEY: str = os.environ.get("FUTWORK_API_KEY", "").strip()
    FUTWORK_AGENT_ID: str = os.environ.get("FUTWORK_AGENT_ID", "").strip()
    FUTWORK_CAMPAIGN_ID: str = os.environ.get("FUTWORK_CAMPAIGN_ID", "").strip()
    # Optional caps for Campaign Information card (read-only in API)
    FUTWORK_MAX_ATTEMPTS: str = os.environ.get("FUTWORK_MAX_ATTEMPTS", "").strip()
    FUTWORK_CALL_RATE_LIMIT: str = os.environ.get("FUTWORK_CALL_RATE_LIMIT", "").strip()

    # Bolna Voice AI (primary calling engine for The Hindu)
    BOLNA_API_KEY: str = os.environ.get("BOLNA_API_KEY", "").strip()
    BOLNA_AGENT_ID: str = os.environ.get("BOLNA_AGENT_ID", "").strip()
    BOLNA_BASE_URL: str = os.environ.get("BOLNA_BASE_URL", "https://api.bolna.ai").strip() or "https://api.bolna.ai"
    BOLNA_WEBHOOK_SECRET: str = os.environ.get("BOLNA_WEBHOOK_SECRET", "").strip()

    # Vaanii AI (preferred calling engine when key + campaign id are set)
    VAANII_API_KEY: str = os.environ.get("VAANII_API_KEY", "").strip()
    VAANII_CAMPAIGN_ID: str = os.environ.get("VAANII_CAMPAIGN_ID", "").strip()
    VAANII_BASE_URL: str = (
        os.environ.get(
            "VAANII_BASE_URL",
            "https://dashboard-backend-1094602230822.asia-south1.run.app",
        ).strip()
        or "https://dashboard-backend-1094602230822.asia-south1.run.app"
    )
    VAANII_WEBHOOK_SECRET: str = os.environ.get("VAANII_WEBHOOK_SECRET", "").strip()
    VAANII_WEBHOOK_URL: str = os.environ.get("VAANII_WEBHOOK_URL", "").strip()
    VAANII_AUTO_REGISTER_WEBHOOK: str = os.environ.get(
        "VAANII_AUTO_REGISTER_WEBHOOK", "true"
    ).strip().lower()
    VAANII_AGENT_NAME: str = (
        os.environ.get("VAANII_AGENT_NAME", "Hindu Bangalore Expo Agent").strip()
        or "Hindu Bangalore Expo Agent"
    )
    # immediate: create lead (manual) then POST /calls/make. auto: let Vaanii's campaign scheduler dial.
    VAANII_DIAL_MODE: str = os.environ.get("VAANII_DIAL_MODE", "immediate").strip().lower() or "immediate"
    VAANII_PUSH_CONCURRENCY: str = os.environ.get("VAANII_PUSH_CONCURRENCY", "5").strip()
    VAANII_RECONCILE_INTERVAL_SECONDS: str = os.environ.get(
        "VAANII_RECONCILE_INTERVAL_SECONDS", "300"
    ).strip()
    # Public base URL of this API (used to build the webhook URL registered on Vaanii).
    PUBLIC_API_URL: str = (
        os.environ.get("PUBLIC_API_URL", "").strip()
        or os.environ.get("RENDER_EXTERNAL_URL", "").strip()
    )

    AUTO_CREATE_LEAD_FROM_ORPHAN_WEBHOOK: str = os.environ.get(
        "AUTO_CREATE_LEAD_FROM_ORPHAN_WEBHOOK", "true"
    ).strip().lower()

    # CSV upload guardrails
    LEAD_UPLOAD_MAX_BYTES: int = int(
        os.environ.get("LEAD_UPLOAD_MAX_BYTES", str(10 * 1024 * 1024))  # 10 MiB
    )

    # Optional Cloudinary mirror for original CSVs. Uploads use Mongo when unset.
    CLOUDINARY_URL: str = os.environ.get("CLOUDINARY_URL", "").strip()

    # WhatsApp (Gupshup) — optional; reminders no-op when unset
    GUPSHUP_TOKEN: str = os.environ.get("GUPSHUP_TOKEN", "").strip()
    GUPSHUP_API_KEY: str = os.environ.get("GUPSHUP_API_KEY", "").strip()
    GUPSHUP_APP_ID: str = os.environ.get("GUPSHUP_APP_ID", "").strip()
    GUPSHUP_SOURCE_PHONE: str = os.environ.get("GUPSHUP_SOURCE_PHONE", "").strip()
    GUPSHUP_BASE_URL: str = "https://api.gupshup.io"

    # Virtual Customer access tier: preview | full | locked
    VC_ACCESS_TIER: str = os.environ.get("VC_ACCESS_TIER", "preview").strip().lower()
    VC_PREVIEW_UNLOCKED_LIMIT: int = int(os.environ.get("VC_PREVIEW_UNLOCKED_LIMIT", "5"))
    VC_PREVIEW_TEASER_LIMIT: int = int(os.environ.get("VC_PREVIEW_TEASER_LIMIT", "15"))
    VC_PREVIEW_DISPOSITION: str = os.environ.get("VC_PREVIEW_DISPOSITION", "Site Visit").strip()

    ROOT_DIR: Path = ROOT_DIR

    @staticmethod
    def _optional_int(raw: str):
        if not raw:
            return None
        try:
            return int(raw.strip())
        except ValueError:
            return None

    @property
    def futwork_max_attempts(self):
        return Settings._optional_int(self.FUTWORK_MAX_ATTEMPTS)

    @property
    def futwork_call_rate_limit(self):
        return Settings._optional_int(self.FUTWORK_CALL_RATE_LIMIT)

    @property
    def auto_create_lead_from_orphan_webhook(self) -> bool:
        return self.AUTO_CREATE_LEAD_FROM_ORPHAN_WEBHOOK not in ("0", "false", "no", "off")

    @property
    def groq_api_keys(self) -> list:
        return [k for k in (self.GROQ_API_KEY_1, self.GROQ_API_KEY_2, self.GROQ_API_KEY_3) if k]

    @property
    def llm_configured(self) -> bool:
        return bool(self.groq_api_keys) or bool(self.OPENAI_API_KEY)

    @property
    def BOLNA_FROM_PHONE(self) -> str:
        """Read at call time so a Render env change does not require a rebuild."""
        return os.environ.get("BOLNA_FROM_PHONE", "").strip()

    @property
    def bolna_enabled(self) -> bool:
        return bool(self.BOLNA_API_KEY and self.BOLNA_AGENT_ID)

    @property
    def futwork_enabled(self) -> bool:
        return bool(self.FUTWORK_API_KEY and self.FUTWORK_CAMPAIGN_ID)

    @property
    def vaanii_enabled(self) -> bool:
        return bool(self.VAANII_API_KEY and self.VAANII_CAMPAIGN_ID)

    @property
    def vaanii_dial_mode(self) -> str:
        return "auto" if self.VAANII_DIAL_MODE == "auto" else "immediate"

    @property
    def vaanii_push_concurrency(self) -> int:
        value = Settings._optional_int(self.VAANII_PUSH_CONCURRENCY) or 5
        return max(1, min(value, 20))

    @property
    def vaanii_reconcile_interval_seconds(self) -> int:
        value = Settings._optional_int(self.VAANII_RECONCILE_INTERVAL_SECONDS)
        return 300 if value is None else max(0, value)

    @property
    def vaanii_auto_register_webhook(self) -> bool:
        return self.VAANII_AUTO_REGISTER_WEBHOOK not in ("0", "false", "no", "off")

    @property
    def calling_provider(self) -> str:
        if self.vaanii_enabled:
            return "vaanii"
        if self.bolna_enabled:
            return "bolna"
        if self.futwork_enabled:
            return "futwork"
        return ""

    @property
    def calling_engine_ready(self) -> bool:
        return bool(self.calling_provider)

    @property
    def calling_agent_id(self) -> str:
        if self.vaanii_enabled:
            return self.VAANII_CAMPAIGN_ID
        return self.BOLNA_AGENT_ID or self.FUTWORK_AGENT_ID

    @property
    def calling_campaign_id(self) -> str:
        if self.vaanii_enabled:
            return self.VAANII_CAMPAIGN_ID
        if self.bolna_enabled:
            return self.BOLNA_AGENT_ID
        return self.FUTWORK_CAMPAIGN_ID

settings = Settings()
