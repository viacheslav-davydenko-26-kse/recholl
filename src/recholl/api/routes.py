"""The `/api` routes. Every one needs a token (`api.auth`)."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends

from recholl import daily
from recholl.api.auth import get_store, now, require_token
from recholl.api.schemas import SettingsOut, SettingsPatch, StatsOut, TodayOut
from recholl.store.protocol import Store

router = APIRouter(prefix="/api", dependencies=[Depends(require_token)])
AppStore = Annotated[Store, Depends(get_store)]
Now = Annotated[datetime, Depends(now)]


@router.get("/today")
def today(store: AppStore, at: Now) -> TodayOut:
    return daily.today_out(store, at)


@router.get("/settings")
def settings(store: AppStore) -> SettingsOut:
    return daily.read_settings(store)


@router.patch("/settings")
def change_settings(patch: SettingsPatch, store: AppStore, at: Now) -> SettingsOut:
    return daily.update_settings(store, patch, at)


@router.get("/stats")
def stats(store: AppStore, at: Now) -> StatsOut:
    return daily.stats(store, at)
