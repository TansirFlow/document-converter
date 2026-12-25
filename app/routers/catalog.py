from __future__ import annotations

from copy import deepcopy

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..bootstrap import get_system_setting, provider_models_state
from ..catalog import PROVIDER_CATALOG
from ..config import get_settings
from ..database import get_db
from ..deps import get_auth_context
from ..models import ProviderConfig

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


@router.get("")
def get_catalog(_ctx=Depends(get_auth_context), db: Session = Depends(get_db)):
    settings = get_settings()
    try:
        configured_mb = int(get_system_setting(db, "max_upload_mb", str(settings.max_upload_mb)))
    except ValueError:
        configured_mb = settings.max_upload_mb
    effective_max_mb = max(1, min(configured_mb, settings.max_upload_mb))
    configs = {item.provider: item for item in db.scalars(select(ProviderConfig)).all()}
    result = []
    for provider_id, provider_meta in PROVIDER_CATALOG.items():
        config = configs.get(provider_id)
        item = deepcopy(provider_meta)
        disabled = set(provider_models_state(config)["disabled_models"]) if config else set()
        item["enabled"] = bool(config and config.enabled)
        item["hasKey"] = bool(config and config.api_key_encrypted)
        for feature in item["features"]:
            feature["max_file_mb"] = min(int(feature.get("max_file_mb") or effective_max_mb), effective_max_mb)
            for model in feature["models"]:
                key = f"{provider_id}:{feature['id']}:{model['id']}"
                model["disabled"] = key in disabled
                reason = ""
                if not item["enabled"]:
                    reason = "供应商已停用"
                elif model["disabled"]:
                    reason = "模型已停用"
                elif feature.get("requires_token") and not item["hasKey"]:
                    reason = "管理员尚未配置 API Key"
                model["available"] = not reason
                model["unavailableReason"] = reason
        result.append(item)
    return {"providers": result, "maxUploadMb": effective_max_mb}
