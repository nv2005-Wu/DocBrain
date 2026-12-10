"""Pydantic v2 请求/响应模型（按业务域分文件，这里统一门面导出）。

调用方继续 `from app.schemas import XxxOut`，无需关心文件拆分。
"""

from app.schemas.auth import (
    LoginIn,
    PasswordChangeIn,
    PasswordResetConfirmIn,
    PasswordResetIn,
    RefreshIn,
    RegisterIn,
    TokenOut,
)
from app.schemas.common import ORMModel, Page
from app.schemas.document import (
    DocumentDetailOut,
    DocumentOut,
    DocumentUpdateIn,
    DocumentVersionCompareOut,
    DocumentVersionDetailOut,
    DocumentVersionOut,
    UploadBatchOut,
    UploadItemOut,
)
from app.schemas.health import HealthOut
from app.schemas.rule import ExtractionRuleIn, ExtractionRuleOut, ExtractionRuleUpdateIn
from app.schemas.run import PipelineEventOut, PipelineRunOut, PipelineStepOut, StepRetryIn
from app.schemas.task import BatchTaskCreateIn, TaskCreateIn, TaskOut
from app.schemas.template import (
    GenerateBatchIn,
    GenerateIn,
    TemplateOut,
    TemplateUpdateIn,
    TemplateVersionDetailOut,
    TemplateVersionOut,
)
from app.schemas.usage import (
    AdminStatsOut,
    AdminUserActionIn,
    AuditOut,
    CostReportOut,
    QuotaOut,
    QuotaUpsertIn,
    UsageOut,
)
from app.schemas.user import ApiKeyCreatedOut, ApiKeyCreateIn, ApiKeyOut, UserOut, UserUpdateIn
from app.schemas.workflow import (
    RunCreateIn,
    RunOut,
    ScheduledJobCreateIn,
    ScheduledJobOut,
    WorkflowCreateIn,
    WorkflowOut,
    WorkflowStepIn,
    WorkflowUpdateIn,
)

__all__ = [
    "ORMModel",
    "Page",
    "RegisterIn",
    "LoginIn",
    "RefreshIn",
    "TokenOut",
    "PasswordResetIn",
    "PasswordResetConfirmIn",
    "PasswordChangeIn",
    "UserOut",
    "UserUpdateIn",
    "ApiKeyCreateIn",
    "ApiKeyOut",
    "ApiKeyCreatedOut",
    "DocumentOut",
    "DocumentDetailOut",
    "DocumentUpdateIn",
    "UploadItemOut",
    "UploadBatchOut",
    "DocumentVersionOut",
    "DocumentVersionDetailOut",
    "DocumentVersionCompareOut",
    "TaskCreateIn",
    "BatchTaskCreateIn",
    "TaskOut",
    "PipelineStepOut",
    "PipelineEventOut",
    "PipelineRunOut",
    "StepRetryIn",
    "TemplateOut",
    "TemplateVersionOut",
    "TemplateVersionDetailOut",
    "TemplateUpdateIn",
    "GenerateIn",
    "GenerateBatchIn",
    "WorkflowStepIn",
    "WorkflowCreateIn",
    "WorkflowUpdateIn",
    "WorkflowOut",
    "RunCreateIn",
    "RunOut",
    "ScheduledJobCreateIn",
    "ScheduledJobOut",
    "UsageOut",
    "QuotaUpsertIn",
    "QuotaOut",
    "CostReportOut",
    "AuditOut",
    "AdminUserActionIn",
    "AdminStatsOut",
    "ExtractionRuleIn",
    "ExtractionRuleUpdateIn",
    "ExtractionRuleOut",
    "HealthOut",
]
