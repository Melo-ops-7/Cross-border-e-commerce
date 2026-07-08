"""Backend Authentication, Registration & Role/Permission Governance (SQLite + PBKDF2-SHA256).

Pure Python stdlib implementation (sqlite3 + hashlib.pbkdf2_hmac + secrets):
- Pre-seeds one demo account per business role plus a Super Admin (`admin`) with full control.
- Supports self-registration (defaulting to least-privilege `viewer` role).
- Super Admin (`admin`) can assign roles & fine-grained extra permissions to any account,
  approve/reject any workflow ticket, and manage global system settings.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from pathlib import Path
import re
import secrets
import sqlite3
import threading
from typing import Any, Optional


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(dt: Optional[datetime] = None) -> str:
    return (dt or _utc_now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hash_password(password: str, salt_hex: Optional[str] = None) -> str:
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return f"pbkdf2_sha256${salt.hex()}${dk.hex()}"


def _verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt_hex, expected_hex = stored_hash.split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        calc = _hash_password(password, salt_hex=salt_hex)
        return hmac.compare_digest(calc, stored_hash)
    except Exception:
        return False


ROLE_CATALOG: dict[str, dict[str, Any]] = {
    "admin": {
        "id": "admin",
        "label": "超级管理员",
        "category": "admin",
        "sc_role": "planner",
        "approver_name": "超级管理员",
        "is_admin": True,
        "dot_class": "dot-purple",
        "desc": "全系统最高权限：可操作全部业务、代审任意审批单、管理账号与分配权限",
    },
    "director": {
        "id": "director",
        "label": "负责人",
        "category": "approver",
        "sc_role": "planner",
        "approver_name": "负责人",
        "is_admin": False,
        "dot_class": "dot-purple",
        "desc": "管理决策与采购高额会签终审（>50万）",
    },
    "procurement_manager": {
        "id": "procurement_manager",
        "label": "采购经理",
        "category": "approver",
        "sc_role": "planner",
        "approver_name": "采购经理",
        "is_admin": False,
        "dot_class": "dot-purple",
        "desc": "采购单审批（1万–50万单审，>50万第1签）",
    },
    "finance": {
        "id": "finance",
        "label": "财务",
        "category": "approver",
        "sc_role": "viewer",
        "approver_name": "财务",
        "is_admin": False,
        "dot_class": "dot-purple",
        "desc": "利润与对账核查、采购高额会签第2签",
    },
    "planner": {
        "id": "planner",
        "label": "计划员",
        "category": "execution",
        "sc_role": "planner",
        "approver_name": "计划员",
        "is_admin": False,
        "dot_class": "dot-blue",
        "desc": "补货测算、发起采购流程及审批通过后执行下发",
    },
    "buyer": {
        "id": "buyer",
        "label": "采购员",
        "category": "execution",
        "sc_role": "buyer",
        "approver_name": "采购员",
        "is_admin": False,
        "dot_class": "dot-blue",
        "desc": "供应商比价、提交采购草稿（不可直接下发或签批）",
    },
    "ads_lead": {
        "id": "ads_lead",
        "label": "广告负责人",
        "category": "approver",
        "sc_role": "viewer",
        "approver_name": "广告负责人",
        "is_admin": False,
        "dot_class": "dot-purple",
        "desc": "广告投放优化与调优申请审批第1签",
    },
    "ops_manager": {
        "id": "ops_manager",
        "label": "运营经理",
        "category": "approver",
        "sc_role": "planner",
        "approver_name": "运营经理",
        "is_admin": False,
        "dot_class": "dot-purple",
        "desc": "选品运营决策与广告调优审批第2签",
    },
    "cs_agent": {
        "id": "cs_agent",
        "label": "客服专员",
        "category": "specialist",
        "sc_role": "viewer",
        "approver_name": "客服专员",
        "is_admin": False,
        "dot_class": "dot-emerald",
        "desc": "客服回复工作台、退货单与根因分析",
    },
    "safety_compliance": {
        "id": "safety_compliance",
        "label": "安全/合规负责人",
        "category": "specialist",
        "sc_role": "viewer",
        "approver_name": "安全/合规负责人",
        "is_admin": False,
        "dot_class": "dot-emerald",
        "desc": "3C 安全升级处置、商品合规预审与政策发布",
    },
    "viewer": {
        "id": "viewer",
        "label": "查看者",
        "category": "readonly",
        "sc_role": "viewer",
        "approver_name": "查看者",
        "is_admin": False,
        "dot_class": "dot-slate",
        "desc": "全模块只读查看（新注册账号默认角色）",
    },
}

PERMISSION_CATALOG: list[dict[str, str]] = [
    {"code": "supply_chain_buy", "label": "发起采购单", "group": "供应链"},
    {"code": "supply_chain_plan", "label": "采购下发与流程续跑", "group": "供应链"},
    {"code": "approve_procurement", "label": "采购经理审批权", "group": "审批链"},
    {"code": "approve_finance", "label": "财务复核审批权", "group": "审批链"},
    {"code": "approve_director", "label": "负责人终签权", "group": "审批链"},
    {"code": "approve_ads", "label": "广告负责人审批权", "group": "审批链"},
    {"code": "approve_ops", "label": "运营经理审批权", "group": "审批链"},
    {"code": "service_manage", "label": "客服工作台高级权限", "group": "客服合规"},
    {"code": "compliance_confirm", "label": "政策发布与合规管理", "group": "客服合规"},
    {"code": "system_admin", "label": "系统设置与阈值配置", "group": "系统管理"},
    {"code": "user_manage", "label": "账号与权限分配", "group": "系统管理"},
]
VALID_PERMISSION_CODES = {p["code"] for p in PERMISSION_CATALOG}

_PERM_TO_APPROVER = {
    "approve_procurement": "采购经理",
    "approve_finance": "财务",
    "approve_director": "负责人",
    "approve_ads": "广告负责人",
    "approve_ops": "运营经理",
}

BUILTIN_DEMO_ACCOUNTS: list[dict[str, str]] = [
    {"username": "admin", "password": "Admin@123", "display_name": "系统管理员", "role": "admin"},
    {"username": "director", "password": "Demo@123", "display_name": "张总", "role": "director"},
    {"username": "pm_manager", "password": "Demo@123", "display_name": "王采购经理", "role": "procurement_manager"},
    {"username": "finance", "password": "Demo@123", "display_name": "李财务", "role": "finance"},
    {"username": "planner", "password": "Demo@123", "display_name": "陈计划员", "role": "planner"},
    {"username": "buyer", "password": "Demo@123", "display_name": "赵采购员", "role": "buyer"},
    {"username": "ads_lead", "password": "Demo@123", "display_name": "周广告主管", "role": "ads_lead"},
    {"username": "ops_manager", "password": "Demo@123", "display_name": "吴运营经理", "role": "ops_manager"},
    {"username": "cs_agent", "password": "Demo@123", "display_name": "林客服专员", "role": "cs_agent"},
    {"username": "compliance", "password": "Demo@123", "display_name": "孙合规主管", "role": "safety_compliance"},
    {"username": "viewer", "password": "Demo@123", "display_name": "访客观察员", "role": "viewer"},
]


class AuthError(Exception):
    """Base authentication / authorization error."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class AuthManager:
    """Thread-safe SQLite-backed user, session, role, and permission manager."""

    SESSION_TTL_HOURS = 24

    def __init__(self, db_path: Optional[str | Path] = None) -> None:
        self._lock = threading.RLock()
        if db_path is None:
            default_path = Path(__file__).resolve().parents[3] / "data" / "auth.db"
            default_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_target = str(default_path)
        elif str(db_path) == ":memory:":
            self._db_target = ":memory:"
        else:
            p = Path(db_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            self._db_target = str(p)

        self._conn = sqlite3.connect(self._db_target, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()
        self._seed_builtin_accounts()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL,
                    extra_permissions TEXT NOT NULL DEFAULT '[]',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    is_builtin INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                """
            )
            self._conn.commit()

    def _seed_builtin_accounts(self) -> None:
        now = _utc_iso()
        with self._lock:
            for acc in BUILTIN_DEMO_ACCOUNTS:
                cur = self._conn.execute("SELECT id FROM users WHERE username = ?", (acc["username"],))
                if cur.fetchone() is not None:
                    continue
                self._conn.execute(
                    """
                    INSERT INTO users (username, display_name, password_hash, role, extra_permissions, is_active, is_builtin, created_at)
                    VALUES (?, ?, ?, ?, '[]', 1, 1, ?)
                    """,
                    (
                        acc["username"],
                        acc["display_name"],
                        _hash_password(acc["password"]),
                        acc["role"],
                        now,
                    ),
                )
            self._conn.commit()

    @staticmethod
    def _serialize_user(row: sqlite3.Row) -> dict[str, Any]:
        role_id = str(row["role"] or "viewer")
        meta = ROLE_CATALOG.get(role_id, ROLE_CATALOG["viewer"])
        try:
            extra_perms = [p for p in json.loads(row["extra_permissions"] or "[]") if p in VALID_PERMISSION_CODES]
        except Exception:
            extra_perms = []

        is_admin = bool(meta.get("is_admin")) or ("user_manage" in extra_perms and "system_admin" in extra_perms and role_id == "admin")
        if role_id == "admin":
            is_admin = True

        # Effective Supply Chain RBAC role
        if is_admin or meta["sc_role"] == "planner" or "supply_chain_plan" in extra_perms:
            effective_sc_role = "planner"
        elif meta["sc_role"] == "buyer" or "supply_chain_buy" in extra_perms:
            effective_sc_role = "buyer"
        else:
            effective_sc_role = "viewer"

        # Effective approver roles for approval state machine
        approver_names: list[str] = []
        if meta["category"] == "approver":
            approver_names.append(meta["approver_name"])
        for perm in extra_perms:
            ap = _PERM_TO_APPROVER.get(perm)
            if ap and ap not in approver_names:
                approver_names.append(ap)
        if is_admin:
            for ap in ("采购经理", "财务", "负责人", "广告负责人", "运营经理", "超级管理员"):
                if ap not in approver_names:
                    approver_names.append(ap)

        # Effective knowledge-base role
        if is_admin or role_id in {"director", "ops_manager", "safety_compliance"} or "compliance_confirm" in extra_perms:
            kb_role = "teacher"
        elif role_id == "cs_agent" or "service_manage" in extra_perms:
            kb_role = "cs_agent"
        else:
            kb_role = "student"

        can_manage_users = is_admin or ("user_manage" in extra_perms)
        can_manage_settings = is_admin or ("system_admin" in extra_perms) or (role_id == "director")

        return {
            "id": int(row["id"]),
            "username": str(row["username"]),
            "display_name": str(row["display_name"]),
            "role": role_id,
            "role_label": meta["label"],
            "category": meta["category"],
            "dot_class": meta["dot_class"],
            "desc": meta["desc"],
            "extra_permissions": extra_perms,
            "is_active": bool(row["is_active"]),
            "is_builtin": bool(row["is_builtin"]),
            "is_admin": is_admin,
            "sc_role": effective_sc_role,
            "approver_name": meta["approver_name"],
            "approver_names": approver_names,
            "kb_role": kb_role,
            "can_manage_users": can_manage_users,
            "can_manage_settings": can_manage_settings,
            "created_at": str(row["created_at"]),
        }

    def _create_session(self, user_id: int) -> str:
        token = secrets.token_urlsafe(32)
        now = _utc_now()
        exp = now + timedelta(hours=self.SESSION_TTL_HOURS)
        with self._lock:
            self._conn.execute(
                "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (token, user_id, _utc_iso(now), _utc_iso(exp)),
            )
            self._conn.commit()
        return token

    def register(self, username: str, password: str, display_name: str = "") -> dict[str, Any]:
        uname = username.strip()
        dname = display_name.strip() or uname
        if not re.match(r"^[A-Za-z0-9_\-]{3,32}$", uname):
            raise AuthError("用户名需为 3–32 位字母、数字、下划线或短横线", status_code=400)
        if len(password or "") < 6:
            raise AuthError("密码长度至少为 6 位", status_code=400)
        if len(dname) > 32:
            raise AuthError("姓名/昵称长度不能超过 32 个字符", status_code=400)

        with self._lock:
            exists = self._conn.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (uname,)).fetchone()
            if exists is not None:
                raise AuthError(f"用户名「{uname}」已被注册，请更换其他用户名", status_code=409)
            now = _utc_iso()
            cur = self._conn.execute(
                """
                INSERT INTO users (username, display_name, password_hash, role, extra_permissions, is_active, is_builtin, created_at)
                VALUES (?, ?, ?, 'viewer', '[]', 1, 0, ?)
                """,
                (uname, dname, _hash_password(password), now),
            )
            self._conn.commit()
            user_id = int(cur.lastrowid)
            row = self._conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

        user = self._serialize_user(row)
        token = self._create_session(user_id)
        return {"token": token, "user": user}

    def login(self, username: str, password: str) -> dict[str, Any]:
        uname = username.strip()
        if not uname or not password:
            raise AuthError("请输入用户名和密码", status_code=400)
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (uname,)).fetchone()
            if row is None or not _verify_password(password, str(row["password_hash"])):
                raise AuthError("用户名或密码错误", status_code=401)
            if not row["is_active"]:
                raise AuthError("该账号已被管理员停用", status_code=403)
            user = self._serialize_user(row)
        token = self._create_session(user["id"])
        return {"token": token, "user": user}

    def authenticate(self, token: Optional[str]) -> Optional[dict[str, Any]]:
        if not token:
            return None
        clean = token.strip()
        if clean.lower().startswith("bearer "):
            clean = clean[7:].strip()
        if not clean:
            return None
        now_iso = _utc_iso()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT u.*, s.expires_at
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token = ?
                """,
                (clean,),
            ).fetchone()
            if row is None:
                return None
            if str(row["expires_at"]) <= now_iso:
                self._conn.execute("DELETE FROM sessions WHERE token = ?", (clean,))
                self._conn.commit()
                return None
            if not row["is_active"]:
                return None
            return self._serialize_user(row)

    def logout(self, token: Optional[str]) -> None:
        if not token:
            return
        clean = token.strip()
        if clean.lower().startswith("bearer "):
            clean = clean[7:].strip()
        if not clean:
            return
        with self._lock:
            self._conn.execute("DELETE FROM sessions WHERE token = ?", (clean,))
            self._conn.commit()

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM users ORDER BY is_builtin DESC, id ASC"
            ).fetchall()
            return [self._serialize_user(r) for r in rows]

    def update_user_permissions(
        self,
        user_id: int,
        role: str,
        extra_permissions: Optional[list[str]] = None,
        is_active: Optional[bool] = None,
        display_name: Optional[str] = None,
    ) -> dict[str, Any]:
        if role not in ROLE_CATALOG:
            raise AuthError(f"无效岗位角色：{role}", status_code=400)
        clean_perms = sorted({p for p in (extra_permissions or []) if p in VALID_PERMISSION_CODES})

        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                raise AuthError("账号不存在", status_code=404)

            next_active = bool(row["is_active"]) if is_active is None else bool(is_active)
            # Protect against demoting or disabling the last active admin
            if str(row["role"]) == "admin" and (role != "admin" or not next_active):
                other_admins = self._conn.execute(
                    "SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin' AND is_active = 1 AND id != ?",
                    (user_id,),
                ).fetchone()["cnt"]
                if int(other_admins) == 0:
                    raise AuthError("至少需保留一位启用的超级管理员，不可降权或停用当前唯一管理员", status_code=400)

            next_name = (display_name or "").strip() or str(row["display_name"])
            self._conn.execute(
                """
                UPDATE users
                SET role = ?, extra_permissions = ?, is_active = ?, display_name = ?
                WHERE id = ?
                """,
                (role, json.dumps(clean_perms), 1 if next_active else 0, next_name, user_id),
            )
            if not next_active:
                self._conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            self._conn.commit()
            updated = self._conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._serialize_user(updated)

    def delete_user(self, user_id: int, operator_id: int) -> None:
        if user_id == operator_id:
            raise AuthError("不能删除当前登录的账号", status_code=400)
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                raise AuthError("账号不存在", status_code=404)
            if row["is_builtin"]:
                raise AuthError("内置角色演示账号不可删除，仅可删除新注册账号", status_code=400)
            self._conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            self._conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            self._conn.commit()

    @staticmethod
    def list_demo_accounts() -> list[dict[str, str]]:
        """Public demo account directory for the login screen during demos."""
        out: list[dict[str, str]] = []
        for acc in BUILTIN_DEMO_ACCOUNTS:
            meta = ROLE_CATALOG[acc["role"]]
            out.append(
                {
                    "username": acc["username"],
                    "password": acc["password"],
                    "display_name": acc["display_name"],
                    "role": acc["role"],
                    "role_label": meta["label"],
                    "desc": meta["desc"],
                }
            )
        return out

    @staticmethod
    def catalog() -> dict[str, Any]:
        return {
            "roles": list(ROLE_CATALOG.values()),
            "permissions": list(PERMISSION_CATALOG),
        }
