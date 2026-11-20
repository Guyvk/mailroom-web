"""AI sorting for TenantScope (slice 62). Every query carries user_id. The AI only decides, for mail that no
correction or rule caught, which of the user's own categories it is listed in: it is stored as a plain
assignment (`AiSort`: message id + category id), shown like any other sorted mail, never a tag or mark, and
beaten by corrections and rules. Nothing here touches a mailbox; nothing from a message is logged (ids and
counts only, error class names)."""

import logging
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import and_, exists, func, select, update
from sqlalchemy.exc import IntegrityError

from . import aisort, ai as ai_mod, categories as cat_mod
from .models import AiSort, Message, User, utcnow

log = logging.getLogger("mailroom_web.aisort")


class AiSortMixin:
    def set_ai_sort(self, enabled: bool):
        if self.user.is_demo:
            raise HTTPException(403)
        self.user.ai_sort_enabled = bool(enabled)
        self.db.merge(self.user)
        self.db.commit()

    def ai_sort_map(self) -> dict:
        """{message id: category id} the AI picked (not the "none" answers). Empty while sorting is switched off:
        the picks stop applying at once (and come back if it is switched on again)."""
        if not self.user.ai_sort_enabled:
            return {}
        return {r.message_id: r.pile for r in self.db.execute(
            select(AiSort.message_id, AiSort.pile).where(AiSort.user_id == self.user.id, AiSort.pile != ""))}

    def ai_sort_usage(self, now=None):
        """(sorted this month on Mailroom's AI, the monthly allowance); allowance 0 = no cap (own AI)."""
        now = now or utcnow()
        used = self.user.ai_sort_count if self.user.ai_sort_month == now.strftime("%Y-%m") else 0
        if self.own_ai_active() is not None:
            return used, 0
        return used, self.settings.ai_sort_monthly_limit

    def _reserve_sort(self, now) -> bool:
        """Count one message against the monthly allowance, atomically, BEFORE the call."""
        month, uid = now.strftime("%Y-%m"), self.user.id
        self.db.execute(update(User).where(User.id == uid, (User.ai_sort_month.is_(None)) | (User.ai_sort_month != month))
                        .values(ai_sort_month=month, ai_sort_count=0))
        res = self.db.execute(update(User).where(
            User.id == uid, User.ai_sort_enabled.is_(True), User.ai_sort_count < self.settings.ai_sort_monthly_limit)
            .values(ai_sort_count=User.ai_sort_count + 1))
        self.db.commit()
        self.db.refresh(self.user)
        return res.rowcount == 1

    def _refund_sort(self):
        self.db.execute(update(User).where(User.id == self.user.id, User.ai_sort_count > 0)
                        .values(ai_sort_count=User.ai_sort_count - 1))
        self.db.commit()
        self.db.refresh(self.user)

    def ai_sort_unoffered(self):
        """(names left out, names offered without their note) for Settings."""
        return aisort.not_offered(self.categories())

    def _sort_client(self, ai, own_http):
        """The AI to use: the user's own when chosen (and never Mailroom's instead), else Mailroom's. None = skip."""
        own = self.own_ai_active()
        if own is not None:
            import json
            if own.model not in json.loads(own.models_json or "[]"):
                return None, True
            try:
                return self._own_provider(own, own_http, timeout=aisort.SORT_TIMEOUT), True
            except ai_mod.AiError:
                return None, True
        return ai, False

    def _has_undecided(self, now) -> bool:
        """Cheap: any stored inbox message in the digest window that the AI has not looked at yet?"""
        since = now - timedelta(days=self.settings.digest_days)
        return bool(self.db.scalar(select(exists().where(
            Message.user_id == self.user.id, Message.direction == "inbox",
            func.coalesce(Message.date, Message.fetched_at) >= since,
            ~exists().where(and_(AiSort.user_id == self.user.id, AiSort.message_id == Message.id))))))

    def ai_sort_run(self, ai, own_http=None, now=None, deadline=None, beat=None, clock=None) -> dict:
        """One batch for this user (the worker calls it after a sync). Never raises, never retries in a loop.
        `deadline` (on `clock()`, default time.monotonic) stops the batch when the sweep's time is used;
        `beat()` is called before each provider call (the worker's heartbeat)."""
        import time
        from . import digest
        clock = clock or time.monotonic
        now = now or utcnow()
        out = {"asked": 0, "assigned": 0, "skipped": 0}
        u = self.user
        if u.is_demo or not u.ai_sort_enabled or (u.ai_sort_pause_until and now < u.ai_sort_pause_until) \
                or aisort.BREAKER.open(now):
            return out
        # Picks for a category that no longer exists: forgotten, so that mail is asked about again.
        known = self.all_bucket_ids()
        stale = [r for r in self.db.scalars(select(AiSort).where(AiSort.user_id == u.id, AiSort.pile != ""))
                 if r.pile not in known]
        for r in stale:
            self._drop(r)
        if stale:
            self.db.commit()
        if not self._has_undecided(now):
            return out
        client, own = self._sort_client(ai, own_http)
        if client is None:
            return out
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today = self.db.scalar(select(func.count()).select_from(AiSort).where(
            AiSort.user_id == u.id, AiSort.asked.is_(True), AiSort.created_at >= day)) or 0
        room = min(aisort.BATCH, aisort.DAILY_CAP - today)
        if room <= 0:
            return out
        opts = aisort.options(self.categories())
        if not opts:
            return out
        sorter = self.sorter()
        decided = set(self.db.scalars(select(AiSort.message_id).where(AiSort.user_id == u.id)))
        for r in digest.build_digest(self, now)["recent"]:
            if r.message_id in decided or (r.from_addr or "").lower() in sorter.corrections:
                continue
            if sorter.bucket_for(r) != sorter.catch_all:
                continue                                   # only what would land in the catch-all
            if out["asked"] >= room or (deadline is not None and clock() >= deadline) or aisort.BREAKER.open(now):
                break
            req = aisort.build_request(r.from_addr, r.subject if r.subject != "(no subject)" else "", r.preview, opts)
            if req is None:                                # looks private: never sent, not asked again
                self._remember(r.message_id, "", False, now)
                out["skipped"] += 1
                continue
            if not own and not self._reserve_sort(now):
                break                                      # the month's allowance is used
            if beat is not None:
                beat()
            try:
                answer = client.sort(*req)
                aisort.BREAKER.ok()
            except Exception as e:
                aisort.BREAKER.failed(now)                         # skip quietly: no content, no fallback, pause
                if not own:
                    self._refund_sort()
                u.ai_sort_pause_until = now + timedelta(minutes=aisort.PAUSE_MINUTES)
                self.db.merge(u)
                self.db.commit()
                log.warning("ai sort failed user=%s error_type=%s", u.id, type(e).__name__)
                break
            out["asked"] += 1
            chosen = aisort.parse_answer(answer, opts)
            if chosen is not None:
                out["assigned"] += 1
            self._remember(r.message_id, cat_mod.bid(chosen) if chosen is not None else "", True, now)
        if out["asked"] or out["skipped"]:
            log.info("ai sort user=%s asked=%d assigned=%d skipped=%d", u.id, out["asked"], out["assigned"], out["skipped"])
        return out

    def _remember(self, message_id, pile, asked, now):
        try:
            with self.db.begin_nested():
                self.db.add(AiSort(user_id=self.user.id, message_id=message_id, pile=pile, asked=asked, created_at=now))
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
