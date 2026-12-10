"""全局配置（对应 PRD 8.3 / 9.1 / 10.2 的技术参数）。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR / ".env", PROJECT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- 基础 ---
    app_name: str = "DocBrain"
    app_version: str = "1.0.0"
    env: str = "dev"
    debug: bool = True
    api_prefix: str = "/api/v1"
    docs_enabled: bool = True
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # --- 安全 / 认证（8.3）---
    secret_key: str = "change-me-in-production-please-use-32bytes+"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7
    login_max_failures: int = 5
    login_lock_minutes: int = 15
    api_rate_limit_per_minute: int = 100
    cors_allow_credentials: bool = True

    # --- 数据库 ---
    database_url: str = "postgresql+asyncpg://docbrain:docbrain@127.0.0.1:5432/docbrain"
    db_echo: bool = False
    db_pool_size: int = 10
    db_max_overflow: int = 20
    auto_create_tables: bool = False

    # --- Redis / Celery ---
    redis_url: str = "redis://127.0.0.1:6379/0"
    celery_broker_url: str = "redis://127.0.0.1:6379/0"
    celery_result_backend: str = "redis://127.0.0.1:6379/1"
    # celery: 走真实队列；inline: 进程内线程执行（本地无 Redis 时可用）
    task_mode: str = "celery"
    worker_concurrency: int = 4
    task_soft_time_limit: int = 600
    task_time_limit: int = 900
    max_concurrent_tasks_per_user: int = 3

    # --- 对象存储（MinIO / S3）---
    s3_endpoint: str = ""  # 为空则退回本地文件存储
    s3_access_key: str = "docbrain"
    s3_secret_key: str = "docbrain123"
    s3_bucket: str = "docbrain"
    s3_region: str = "us-east-1"
    s3_secure: bool = False
    local_storage_dir: str = str(PROJECT_DIR / "storage")

    # --- 文档处理（10.3）---
    max_upload_size_mb: int = 50
    allowed_extensions: str = "pdf,doc,docx,xls,xlsx,jpg,jpeg,png,bmp,tif,tiff"
    soft_delete_days: int = 7
    encrypt_files: bool = True
    encryption_key: str = "0123456789abcdef0123456789abcdef"  # 32 bytes
    preview_max_mb: int = 60

    # --- OCR（6.4）---
    ocr_engine: str = "paddle"  # paddle | mock
    ocr_lang: str = "ch"
    ocr_use_gpu: bool = False
    ocr_min_text_ratio: float = 0.02  # 文本层过少时判定为扫描件，转 OCR
    ocr_image_dpi: int = 200
    ocr_max_pages: int = 200

    # --- 信息提取（6.5）---
    ie_keyword_top_k: int = 10
    ie_max_tables: int = 50

    # --- 轻量版面分析（可选增强，失败自动回退到纯几何表格算法）---
    layout_enabled: bool = True
    layout_model_path: str = str(
        BACKEND_DIR / "models" / "doclayout_yolo" / "doclayout_yolo_docstructbench_imgsz1024.onnx"
    )
    layout_imgsz: int = 1024
    layout_conf: float = 0.25
    layout_iou: float = 0.45

    # --- LLM（默认关闭，仅 S-02 合同审查类场景可选启用）---
    llm_enabled: bool = False
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_timeout: int = 60

    # --- Agent 编排（默认关闭；开启后 LLM 只做「类型路由 + 结果评审」，
    #     执行仍是确定性链路，评审不通过才回退重跑。LLM 未配置时自动降级为规则判定。）
    agent_enabled: bool = False
    agent_router: bool = True
    agent_review: bool = True
    agent_max_review_rounds: int = 2
    agent_min_field_coverage: float = 0.5
    # 预算护栏：单 run 内 LLM 调用的 token / 金额上限。0 表示不限制该维度。
    # 超限不是失败：拒绝发起新调用，让 router/reviewer 走既有规则降级。
    agent_max_tokens: int = 100000
    agent_max_cost: float = 1.0
    # 单价（元 / 1K tokens）：输入与输出分别计价，按实际网关模型调整。
    llm_input_price_per_1k: float = 0.001
    llm_output_price_per_1k: float = 0.004

    # --- 成本与配额（6.9）---
    cost_per_page: float = 0.05  # 元/页，用于成本报表估算
    default_monthly_pages: int = 2000
    quota_alert_ratio: float = 0.8
    alert_webhook_url: str = ""
    webhook_allow_private: bool = False
    webhook_timeout_seconds: float = 5.0

    # --- 执行内核 / 安全 ---
    pipeline_stale_seconds: int = 900
    # 租约：抢占后必须在 TTL 内续约，超时后其他 worker 才能接管；TTL 应远大于心跳间隔
    pipeline_lease_seconds: int = 120
    pipeline_heartbeat_seconds: int = 20
    # 单次 run 的全局时限，防止评审回退 + 步骤重试组合出失控的长循环
    pipeline_max_seconds: int = 1800
    template_render_timeout_seconds: int = 30
    virus_scan_mode: str = "eicar"  # eicar | clamd | off
    clamav_host: str = ""
    clamav_port: int = 3310

    # --- 日志 / 监控（8.5）---
    log_json: bool = True
    log_level: str = "INFO"

    @field_validator("task_mode")
    @classmethod
    def _check_task_mode(cls, v: str) -> str:
        v = v.lower().strip()
        if v not in {"celery", "inline"}:
            raise ValueError("TASK_MODE 只能是 celery 或 inline")
        return v

    @field_validator("ocr_engine")
    @classmethod
    def _check_ocr(cls, v: str) -> str:
        v = v.lower().strip()
        if v not in {"paddle", "mock"}:
            raise ValueError("OCR_ENGINE 只能是 paddle 或 mock")
        return v

    @field_validator("virus_scan_mode")
    @classmethod
    def _check_virus_scan(cls, v: str) -> str:
        v = v.lower().strip()
        if v not in {"off", "eicar", "clamd"}:
            raise ValueError("VIRUS_SCAN_MODE 只能是 off / eicar / clamd")
        return v

    @model_validator(mode="after")
    def _validate_production_secrets(self) -> Settings:
        if self.env.lower() in {"prod", "production"}:
            insecure_secret = self.secret_key.startswith("change-me") or len(self.secret_key) < 32
            insecure_encryption = self.encryption_key == "0123456789abcdef0123456789abcdef"
            if insecure_secret:
                raise ValueError("生产环境必须配置至少 32 字节的 SECRET_KEY")
            if self.encrypt_files and insecure_encryption:
                raise ValueError("生产环境必须配置新的 ENCRYPTION_KEY")
            if self.virus_scan_mode == "clamd" and not self.clamav_host:
                raise ValueError("生产环境启用 CLAMAV 时必须配置 CLAMAV_HOST")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def allowed_ext_set(self) -> set[str]:
        return {e.strip().lower().lstrip(".") for e in self.allowed_extensions.split(",") if e.strip()}

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def local_storage_path(self) -> Path:
        p = Path(self.local_storage_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
