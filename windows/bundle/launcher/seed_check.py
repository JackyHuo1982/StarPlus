"""Shared recovery checks for offline staging and first boot. No secrets in the manifest."""
import hashlib
import json
from pathlib import Path

TABLES = (
    "questions", "exam_points", "knowledge_nodes", "knowledge_edges",
    "question_exam_points", "exam_point_knowledge_map", "haystack_questions_vec",
    "haystack_exam_points_vec", "model_configs", "speech_config", "user_mistakes",
    "media_assets", "solve_runs", "solve_snapshots", "users",
)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def media_files(directory):
    return {file.relative_to(directory).as_posix(): digest(file)
            for file in sorted(directory.rglob("*")) if file.is_file()}


def files(bundle, profile, family):
    seed = bundle / "seed"
    dump = seed / "starplus_seed.dump"
    if not dump.is_file() or not dump.stat().st_size:
        raise RuntimeError("缺少有效的种子数据库，禁止继续安装。")
    result = {"dump": digest(dump), "media": media_files(seed / "media"), "family": family}
    if family:
        required = (".env", "admin_code.local.txt", "family-key-import.pending")
        result["profile"] = {name: digest(profile / name) for name in required}
        if not (bundle / "launcher/family_keys.py").is_file():
            raise RuntimeError("缺少家庭凭据绑定组件。")
    return result


def verify_seed(bundle, profile, family):
    manifest = bundle / "seed/manifest.json"
    if not manifest.is_file():
        raise RuntimeError("缺少种子校验清单，请核对同一批次的家庭资料。")
    expected = json.loads(manifest.read_text(encoding="utf8"))
    actual = files(bundle, profile, family)
    if expected["files"] != actual:
        raise RuntimeError("种子或配置校验失败，禁止混用不同批次资料。")
    for name, checksum in expected["profile_media"].items():
        root = (profile / "media").resolve()
        path = (root / name).resolve()
        if not path.is_relative_to(root) or digest(path) != checksum:
            raise RuntimeError("家庭学习图片校验失败。")
    return digest(manifest)


def inspect_tables(sql, family):
    counts = {table: int(sql(f'SELECT count(*) FROM "{table}"')) for table in TABLES}
    if not all(counts[name] > 0 for name in TABLES[:8]):
        raise RuntimeError("种子题库、知识图谱、考点、关联或向量为空。")
    for table in ("questions", "exam_points"):
        invalid = sql(f"""SELECT count(*) FROM haystack_{table}_vec v
            LEFT JOIN {table} t ON t.id = v.id
            WHERE t.id IS NULL OR v.embedding IS NULL OR vector_dims(v.embedding) <> 768""")
        if int(invalid):
            raise RuntimeError("种子向量维度或关联异常。")
    if family:
        if sql("""SELECT count(*) FROM model_configs
            WHERE role_key IN ('vision','coach','diagram','embedding')
              AND model_name <> '' AND api_key_encrypted LIKE 'fernet:v1:%'""") != "4":
            raise RuntimeError("家庭种子缺少完整的四角色可迁移模型配置。")
        if sql("SELECT count(*) FROM speech_config WHERE id=1") != "1":
            raise RuntimeError("家庭语音配置缺失。")
    return counts


def verify_tables(bundle, sql):
    manifest = json.loads((bundle / "seed/manifest.json").read_text(encoding="utf8"))
    if inspect_tables(sql, manifest["files"]["family"]) != manifest["counts"]:
        raise RuntimeError("还原后核心表记录数量不匹配。")
