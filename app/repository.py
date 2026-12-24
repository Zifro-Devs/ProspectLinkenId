from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .errors import ProviderError

PROFILE_SELECT_COLUMNS = (
    "id, person_id, profile_url, full_name, headline, about, job_title, company_name, company_domain, "
    "location, country_code, experience, education, skills, connections, source_updated_at, "
    "search_id, contacted_at, created_at, updated_at"
)
SORT_COLUMNS = {
    "created_at": "created_at",
    "updated_at": "updated_at",
    "name": "full_name",
    "job_title": "job_title",
    "company": "company_name",
}

_INSERT_PROFILE_SQL = """
insert into profiles (
    id, person_id, profile_url, full_name, headline, about, job_title, company_name,
    company_domain, location, country_code, experience, education, skills, connections,
    source_updated_at, raw, search_id, created_at, updated_at
) values (
    %s, %s, %s, %s, %s, %s, %s, %s,
    %s, %s, %s, %s, %s, %s, %s,
    %s, %s, %s::uuid, %s, %s
)
on conflict do nothing
returning id
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ts(value: Any) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _jsonable(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _clean_row(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {key: _jsonable(val) for key, val in row.items()}


def _like(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class Repository:
    """Acceso a PostgreSQL local mediante psycopg (sin ORM)."""

    def __init__(self, dsn: str, *, connect_timeout: int = 10):
        if not dsn:
            raise ProviderError("PostgreSQL no está configurado: falta DATABASE_URL.")
        try:
            self._conn = psycopg.connect(
                dsn,
                row_factory=dict_row,
                connect_timeout=connect_timeout,
                autocommit=True,
            )
        except psycopg.Error as exc:
            raise ProviderError(f"PostgreSQL: no se pudo conectar a la base de datos: {exc}") from exc

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:  # noqa: BLE001
            pass

    def __enter__(self) -> "Repository":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _fetchall(self, query: str, params: Any = None) -> list[dict[str, Any]]:
        try:
            with self._conn.cursor() as cur:
                cur.execute(query, params)
                return list(cur.fetchall()) if cur.description else []
        except psycopg.Error as exc:
            raise ProviderError(f"PostgreSQL: {exc}") from exc

    def _fetchone(self, query: str, params: Any = None) -> dict[str, Any] | None:
        rows = self._fetchall(query, params)
        return rows[0] if rows else None

    def _execute(self, query: str, params: Any = None) -> None:
        try:
            with self._conn.cursor() as cur:
                cur.execute(query, params)
        except psycopg.Error as exc:
            raise ProviderError(f"PostgreSQL: {exc}") from exc

    def ping(self) -> None:
        row = self._fetchone("select 1 as ok")
        if not row or row.get("ok") != 1:
            raise ProviderError("PostgreSQL: respuesta inesperada en el ping.")

    # ------------------------------------------------------------------ searches
    def insert_search(self, row: dict[str, Any]) -> dict[str, Any]:
        search_id = str(row.get("id") or uuid.uuid4())
        created_at = _ts(row.get("created_at")) or _now()
        query = """
            insert into searches (
                id, filters, actor_input, requested_count, returned_count, delivered_count,
                skipped_count, estimated_cost_usd, cost_usd, status, execution_mode,
                apify_run_id, apify_dataset_id, error, summary, created_at
            ) values (
                %s::uuid, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s
            )
        """
        params = (
            search_id,
            Jsonb(row.get("filters") or {}),
            Jsonb(row.get("actor_input") or {}),
            int(row.get("requested_count") or 0),
            int(row.get("returned_count") or 0),
            int(row.get("delivered_count") or 0),
            int(row.get("skipped_count") or 0),
            row.get("estimated_cost_usd"),
            row.get("cost_usd"),
            row.get("status") or "pending",
            row.get("execution_mode") or "run",
            row.get("apify_run_id"),
            row.get("apify_dataset_id"),
            row.get("error"),
            Jsonb(row.get("summary") or {}),
            created_at,
        )
        self._execute(query, params)
        stored = self.get_search(search_id)
        if stored:
            return stored
        return {**row, "id": search_id}

    def update_search(self, search_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        allowed = {
            "returned_count",
            "delivered_count",
            "skipped_count",
            "estimated_cost_usd",
            "cost_usd",
            "status",
            "error",
            "summary",
            "completed_at",
            "apify_run_id",
            "apify_dataset_id",
        }
        sets: list[str] = []
        params: list[Any] = []
        for key, value in patch.items():
            if key not in allowed:
                continue
            if key == "summary":
                value = Jsonb(value or {})
            elif key == "completed_at":
                value = _ts(value)
            sets.append(f"{key} = %s")
            params.append(value)
        if not sets:
            return self.get_search(search_id) or {}
        params.append(search_id)
        query = f"update searches set {', '.join(sets)} where id = %s::uuid returning *"
        row = self._fetchone(query, params)
        if row is None:
            return {}
        return _clean_row(row) or {}

    def get_search(self, search_id: str) -> dict[str, Any] | None:
        try:
            row = self._fetchone("select * from searches where id = %s::uuid", (search_id,))
        except ProviderError:
            return None
        return _clean_row(row)

    def list_searches(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self._fetchall(
            "select * from searches order by created_at desc limit %s",
            (max(1, int(limit)),),
        )
        return [_clean_row(row) or {} for row in rows]

    # ----------------------------------------------------------- search datasets
    def register_dataset(self, search_id: str | None, dataset_id: str) -> None:
        if not dataset_id:
            return
        self._execute(
            """
            insert into search_datasets (id, search_id, dataset_id, created_at)
            values (%s::uuid, %s::uuid, %s, %s)
            on conflict (dataset_id) do nothing
            """,
            (str(uuid.uuid4()), search_id, dataset_id, _now()),
        )

    def list_search_datasets(self, search_id: str | None = None, limit: int = 5000) -> list[dict[str, Any]]:
        if search_id:
            rows = self._fetchall(
                """
                select id, search_id, dataset_id, created_at
                from search_datasets where search_id = %s::uuid
                order by created_at desc limit %s
                """,
                (search_id, max(1, int(limit))),
            )
        else:
            rows = self._fetchall(
                """
                select id, search_id, dataset_id, created_at
                from search_datasets order by created_at desc limit %s
                """,
                (max(1, int(limit)),),
            )
        return [_clean_row(row) or {} for row in rows]

    def get_all_dataset_ids(self, limit: int = 5000) -> list[str]:
        rows = self.list_search_datasets(limit=limit)
        seen: set[str] = set()
        result: list[str] = []
        for row in rows:
            dataset_id = row.get("dataset_id")
            if dataset_id and dataset_id not in seen:
                seen.add(dataset_id)
                result.append(dataset_id)
        return result

    def get_all_person_ids(self, limit: int = 10000) -> list[str]:
        rows = self._fetchall(
            "select person_id from profiles order by created_at desc limit %s",
            (max(1, int(limit)),),
        )
        seen: set[str] = set()
        result: list[str] = []
        for row in rows:
            pid = row.get("person_id")
            if pid and pid not in seen:
                seen.add(pid)
                result.append(pid)
        return result

    def get_profile_stats_count(self) -> int:
        row = self._fetchone("select count(*) as count from profiles")
        return int((row or {}).get("count") or 0)

    # ------------------------------------------------------------------ profiles
    def find_existing_keys(
        self,
        person_ids: list[str],
        profile_urls: list[str],
    ) -> tuple[set[str], set[str]]:
        if not person_ids and not profile_urls:
            return set(), set()
        rows = self._fetchall(
            """
            select person_id, profile_url from profiles
            where person_id = any(%s) or profile_url = any(%s)
            """,
            (list(person_ids), list(profile_urls)),
        )
        existing_ids = {row["person_id"] for row in rows if row.get("person_id")}
        existing_urls = {row["profile_url"] for row in rows if row.get("profile_url")}
        return existing_ids, existing_urls

    def insert_profiles(self, rows: list[dict[str, Any]]) -> tuple[int, int]:
        """Inserta evitando duplicados (person_id y profile_url únicos). Devuelve (insertados, omitidos)."""
        seen_ids: set[str] = set()
        seen_urls: set[str] = set()
        candidates: list[dict[str, Any]] = []
        for row in rows:
            pid = row.get("person_id")
            url = row.get("profile_url")
            if not pid:
                continue
            if pid in seen_ids or (url and url in seen_urls):
                continue
            seen_ids.add(pid)
            if url:
                seen_urls.add(url)
            candidates.append(row)

        inserted = 0
        now = _now()
        try:
            with self._conn.transaction():
                with self._conn.cursor() as cur:
                    for row in candidates:
                        params = (
                            str(uuid.uuid4()),
                            row.get("person_id"),
                            row.get("profile_url"),
                            row.get("full_name"),
                            row.get("headline"),
                            row.get("about"),
                            row.get("job_title"),
                            row.get("company_name"),
                            row.get("company_domain"),
                            row.get("location"),
                            row.get("country_code"),
                            Jsonb(row.get("experience") or []),
                            Jsonb(row.get("education") or []),
                            Jsonb(row.get("skills") or []),
                            row.get("connections"),
                            _ts(row.get("source_updated_at")),
                            Jsonb(row.get("raw") or {}),
                            row.get("search_id"),
                            now,
                            now,
                        )
                        cur.execute(_INSERT_PROFILE_SQL, params)
                        if cur.fetchone() is not None:
                            inserted += 1
        except psycopg.Error as exc:
            raise ProviderError(f"PostgreSQL: error al guardar perfiles: {exc}") from exc
        skipped = len(rows) - inserted
        return inserted, max(0, skipped)

    @staticmethod
    def _profile_where(q: str, job_title: str, location: str) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if q.strip():
            clauses.append("full_name ilike %s escape '\\'")
            params.append(_like(q.strip()))
        if job_title.strip():
            clauses.append("job_title ilike %s escape '\\'")
            params.append(_like(job_title.strip()))
        if location.strip():
            clauses.append("location ilike %s escape '\\'")
            params.append(_like(location.strip()))
        where = f"where {' and '.join(clauses)}" if clauses else ""
        return where, params

    def list_profiles(
        self,
        *,
        q: str = "",
        job_title: str = "",
        location: str = "",
        sort: str = "created_at",
        order: str = "desc",
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[dict[str, Any]], int]:
        column = SORT_COLUMNS.get(sort, "created_at")
        direction = "asc" if str(order).lower() == "asc" else "desc"
        page = max(1, int(page))
        page_size = min(200, max(1, int(page_size)))
        offset = (page - 1) * page_size
        where, params = self._profile_where(q, job_title, location)

        count_row = self._fetchone(f"select count(*) as total from profiles {where}", params)
        total = int((count_row or {}).get("total") or 0)
        rows = self._fetchall(
            f"""
            select {PROFILE_SELECT_COLUMNS} from profiles
            {where}
            order by {column} {direction} nulls last
            limit %s offset %s
            """,
            [*params, page_size, offset],
        )
        return [_clean_row(row) or {} for row in rows], total

    def set_profile_contacted(self, profile_id: str, contacted: bool) -> dict[str, Any] | None:
        value = _now() if contacted else None
        try:
            row = self._fetchone(
                "update profiles set contacted_at = %s, updated_at = now() where id = %s::uuid returning id, contacted_at",
                (value, profile_id),
            )
        except ProviderError:
            return None
        return _clean_row(row)

    def get_profile(self, profile_id: str) -> dict[str, Any] | None:
        try:
            row = self._fetchone(
                f"select {PROFILE_SELECT_COLUMNS}, raw from profiles where id = %s::uuid",
                (profile_id,),
            )
        except ProviderError:
            return None
        return _clean_row(row)

    def iter_profiles_for_export(
        self,
        *,
        q: str = "",
        job_title: str = "",
        location: str = "",
        search_id: str | None = None,
        batch_size: int = 500,
    ) -> Iterator[dict[str, Any]]:
        offset = 0
        where, params = self._profile_where(q, job_title, location)
        if search_id:
            where = (where + " and " if where else "where ") + "search_id = %s::uuid"
            params.append(search_id)
        while True:
            rows = self._fetchall(
                f"""
                select {PROFILE_SELECT_COLUMNS} from profiles
                {where}
                order by created_at desc
                limit %s offset %s
                """,
                [*params, batch_size, offset],
            )
            if not rows:
                break
            for row in rows:
                yield _clean_row(row) or {}
            if len(rows) < batch_size:
                break
            offset += batch_size

    def get_latest_search(self) -> dict[str, Any] | None:
        row = self._fetchone(
            "select id, hidden_at, created_at from searches where status = 'completed' order by created_at desc limit 1"
        )
        return _clean_row(row)

    def get_latest_search_id(self) -> str | None:
        row = self.get_latest_search()
        if not row or not row.get("id"):
            return None
        return str(row["id"])

    def hide_search(self, search_id: str) -> dict[str, Any] | None:
        """Oculta una búsqueda de la vista; los perfiles permanecen para deduplicación."""
        row = self._fetchone(
            "update searches set hidden_at = now() where id = %s::uuid returning id, hidden_at",
            (search_id,),
        )
        return _clean_row(row)

    def get_results_ai_summary(
        self,
        search_id: str | None = None,
        prompt_hash: str | None = None,
    ) -> dict[str, int]:
        where = "where p.search_id = %s::uuid" if search_id else ""
        params: list[Any] = []
        completed_filter = "a.status = 'completed'"
        if prompt_hash:
            completed_filter += " and a.prompt_hash = %s"
            params.append(prompt_hash)
        if search_id:
            params.append(search_id)
        row = self._fetchone(
            f"""
            select count(*) as total,
                   count(*) filter (where {completed_filter}) as with_ai,
                   count(*) filter (where a.status = 'failed') as failed
            from profiles p
            left join ai_analyses a on a.profile_id = p.id
            {where}
            """,
            params,
        ) or {}
        total = int(row.get("total") or 0)
        with_ai = int(row.get("with_ai") or 0)
        return {
            "total": total,
            "with_ai": with_ai,
            "failed": int(row.get("failed") or 0),
            "pending": max(0, total - with_ai),
        }

    def list_results(
        self,
        *,
        q: str = "",
        search_id: str | None = None,
        sort: str = "probability",
        order: str = "desc",
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[dict[str, Any]], int]:
        """Perfiles unidos con su análisis IA, ordenados por probabilidad por defecto."""
        page = max(1, int(page))
        page_size = min(200, max(1, int(page_size)))
        offset = (page - 1) * page_size
        clauses: list[str] = []
        params: list[Any] = []
        if search_id:
            clauses.append("p.search_id = %s::uuid")
            params.append(search_id)
        if q.strip():
            clauses.append("p.full_name ilike %s escape '\\'")
            params.append(_like(q.strip()))
        where = f"where {' and '.join(clauses)}" if clauses else ""
        count_row = self._fetchone(f"select count(*) as total from profiles p {where}", params)
        total = int((count_row or {}).get("total") or 0)

        direction = "asc" if str(order).lower() == "asc" else "desc"
        if sort == "created_at":
            order_sql = f"p.created_at {direction} nulls last"
        elif sort == "name":
            order_sql = f"p.full_name {direction} nulls last"
        else:
            order_sql = "case when a.probability is null then 1 else 0 end, a.probability desc nulls last, a.analyzed_at desc nulls last, p.created_at desc"

        rows = self._fetchall(
            f"""
            select p.id, p.person_id, p.profile_url, p.full_name, p.headline, p.about, p.job_title,
                   p.company_name, p.company_domain, p.location, p.country_code, p.experience,
                   p.education, p.skills, p.connections, p.source_updated_at, p.contacted_at, p.created_at, p.updated_at,
                   a.status as ai_status, a.probability, a.band, a.profile_brief, a.reason,
                   a.factors, a.risk_flags, a.analyzed_at, a.model as ai_model, a.error as ai_error
            from profiles p
            left join ai_analyses a on a.profile_id = p.id
            {where}
            order by {order_sql}
            limit %s offset %s
            """,
            [*params, page_size, offset],
        )
        return [_clean_row(row) or {} for row in rows], total

    # ------------------------------------------------------------------- IA
    def list_profiles_for_ai(
        self,
        prompt_hash: str,
        *,
        profile_ids: list[str] | None = None,
        search_id: str | None = None,
        force: bool = False,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        conditions: list[str] = []
        params: list[Any] = []
        if search_id:
            conditions.append("p.search_id = %s::uuid")
            params.append(search_id)
        if profile_ids:
            conditions.append("p.id::text = any(%s)")
            params.append([str(pid) for pid in profile_ids])
        if not force:
            conditions.append(
                "(a.id is null or a.status is distinct from 'completed' or a.prompt_hash is distinct from %s)"
            )
            params.append(prompt_hash)
        where = f"where {' and '.join(conditions)}" if conditions else ""
        limit_sql = ""
        if limit is not None:
            limit_sql = "limit %s"
            params.append(max(1, int(limit)))
        rows = self._fetchall(
            f"""
            select p.id, p.person_id, p.full_name, p.headline, p.about, p.job_title, p.company_name,
                   p.company_domain, p.location, p.country_code, p.experience, p.education, p.skills,
                   p.connections, p.source_updated_at, p.raw, p.created_at,
                   a.id as analysis_id, a.status as analysis_status, a.prompt_hash as analysis_prompt_hash
            from profiles p
            left join ai_analyses a on a.profile_id = p.id
            {where}
            order by p.created_at desc
            {limit_sql}
            """,
            params,
        )
        return [_clean_row(row) or {} for row in rows]

    def upsert_ai_analysis(self, row: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        analyzed_at = _ts(row.get("analyzed_at")) or now
        query = """
            insert into ai_analyses (
                id, profile_id, status, probability, band, profile_brief, reason, factors, risk_flags,
                model, prompt_hash, error, input_tokens, output_tokens, cost_usd, raw_response,
                analyzed_at, created_at, updated_at
            ) values (
                %s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s
            )
            on conflict (profile_id) do update set
                status = excluded.status,
                probability = excluded.probability,
                band = excluded.band,
                profile_brief = excluded.profile_brief,
                reason = excluded.reason,
                factors = excluded.factors,
                risk_flags = excluded.risk_flags,
                model = excluded.model,
                prompt_hash = excluded.prompt_hash,
                error = excluded.error,
                input_tokens = excluded.input_tokens,
                output_tokens = excluded.output_tokens,
                cost_usd = excluded.cost_usd,
                raw_response = excluded.raw_response,
                analyzed_at = excluded.analyzed_at,
                updated_at = excluded.updated_at
            returning *
        """
        params = (
            str(uuid.uuid4()),
            row.get("profile_id"),
            row.get("status") or "completed",
            row.get("probability"),
            row.get("band"),
            row.get("profile_brief"),
            row.get("reason"),
            Jsonb(row.get("factors") or []),
            Jsonb(row.get("risk_flags") or []),
            row.get("model"),
            row.get("prompt_hash"),
            row.get("error"),
            row.get("input_tokens"),
            row.get("output_tokens"),
            row.get("cost_usd"),
            Jsonb(row.get("raw_response")) if row.get("raw_response") is not None else None,
            analyzed_at,
            now,
            now,
        )
        stored = self._fetchone(query, params)
        return _clean_row(stored) or {}

    def get_profile_analysis(self, profile_id: str) -> dict[str, Any] | None:
        try:
            row = self._fetchone(
                "select * from ai_analyses where profile_id = %s::uuid",
                (profile_id,),
            )
        except ProviderError:
            return None
        return _clean_row(row)

    def list_ai_analyses(
        self,
        *,
        q: str = "",
        band: str = "",
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[dict[str, Any]], int]:
        page = max(1, int(page))
        page_size = min(200, max(1, int(page_size)))
        offset = (page - 1) * page_size
        clauses = ["a.status = 'completed'"]
        params: list[Any] = []
        if q.strip():
            clauses.append("p.full_name ilike %s escape '\\'")
            params.append(_like(q.strip()))
        if band.strip():
            clauses.append("a.band = %s")
            params.append(band.strip().lower())
        where = "where " + " and ".join(clauses)
        count_row = self._fetchone(
            f"""
            select count(*) as total
            from ai_analyses a join profiles p on p.id = a.profile_id
            {where}
            """,
            params,
        )
        total = int((count_row or {}).get("total") or 0)
        rows = self._fetchall(
            f"""
            select p.id as profile_id, p.person_id, p.full_name, p.headline, p.job_title,
                   p.company_name, p.company_domain, p.location, p.country_code, p.profile_url,
                   p.created_at as profile_created_at,
                   a.id as analysis_id, a.probability, a.band, a.profile_brief, a.reason,
                   a.factors, a.risk_flags, a.model, a.prompt_hash, a.cost_usd, a.analyzed_at
            from ai_analyses a join profiles p on p.id = a.profile_id
            {where}
            order by a.probability desc nulls last, a.analyzed_at desc
            limit %s offset %s
            """,
            [*params, page_size, offset],
        )
        return [_clean_row(row) or {} for row in rows], total

    def get_ai_stats(self, prompt_hash: str | None) -> dict[str, Any]:
        row = self._fetchone(
            """
            select
                (select count(*) from profiles) as total_profiles,
                count(*) filter (where status = 'completed') as analyzed_any,
                count(*) filter (where status = 'completed' and prompt_hash = %s) as analyzed_current,
                count(*) filter (where status = 'failed') as failed_count,
                coalesce(sum(cost_usd), 0) as total_ai_cost_usd
            from ai_analyses
            """,
            (prompt_hash or "",),
        ) or {}
        return {
            "total_profiles": int(row.get("total_profiles") or 0),
            "analyzed_any": int(row.get("analyzed_any") or 0),
            "analyzed_current": int(row.get("analyzed_current") or 0),
            "failed_count": int(row.get("failed_count") or 0),
            "total_ai_cost_usd": round(float(row.get("total_ai_cost_usd") or 0), 6),
        }

    # --------------------------------------------------------------------- stats
    def get_stats(self) -> dict[str, Any]:
        profiles_count = self.get_profile_stats_count()
        search_row = self._fetchone(
            """
            select
                count(*) as searches_count,
                count(*) filter (where status = 'completed') as completed_searches,
                count(*) filter (where status = 'failed') as failed_searches,
                coalesce(sum(delivered_count), 0) as delivered_total,
                coalesce(sum(requested_count), 0) as requested_total,
                coalesce(sum(cost_usd), 0) as cost_total_usd,
                coalesce(sum(estimated_cost_usd), 0) as estimated_cost_total_usd
            from searches
            """
        ) or {}
        dataset_row = self._fetchone("select count(*) as count from search_datasets") or {}
        return {
            "profiles_count": profiles_count,
            "searches_count": int(search_row.get("searches_count") or 0),
            "completed_searches": int(search_row.get("completed_searches") or 0),
            "failed_searches": int(search_row.get("failed_searches") or 0),
            "delivered_total": int(search_row.get("delivered_total") or 0),
            "requested_total": int(search_row.get("requested_total") or 0),
            "cost_total_usd": round(float(search_row.get("cost_total_usd") or 0), 6),
            "estimated_cost_total_usd": round(float(search_row.get("estimated_cost_total_usd") or 0), 6),
            "datasets_count": int(dataset_row.get("count") or 0),
        }
