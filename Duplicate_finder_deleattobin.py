import os
import shutil
import hashlib
from pathlib import Path
from collections import defaultdict
from datetime import datetime
import streamlit as st
from PIL import Image
import imagehash
from send2trash import send2trash

st.set_page_config(page_title="ค้นหาไฟล์ซ้ำและรูปภาพคล้ายกัน", page_icon="🗂️", layout="wide")

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}

def get_file_hash(filepath: Path, chunk_size: int = 65536) -> str:
    """คำนวณค่า MD5 Hash ของไฟล์"""
    hasher = hashlib.md5()
    with open(filepath, "rb") as f:
        while chunk := f.read(chunk_size):
            hasher.update(chunk)
    return hasher.hexdigest()

def format_size(size_bytes: int) -> str:
    """แปลงขนาดไฟล์ให้อ่านง่าย"""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size_bytes < 1024:
            return f"{size_bytes:.2f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.2f} PB"

def get_files(folder_path: str, include_subfolders: bool, ignore_empty: bool, extensions: list, exclude_dir: Path = None):
    """รวบรวมรายชื่อไฟล์ทั้งหมดตามเงื่อนไข"""
    base_path = Path(folder_path)
    if include_subfolders:
        files_iter = (Path(root) / file for root, _, files in os.walk(base_path) for file in files)
    else:
        files_iter = (p for p in base_path.iterdir() if p.is_file())

    valid_files = []
    for file_path in files_iter:
        try:
            # ข้ามโฟลเดอร์ปลายทางที่ใช้เก็บไฟล์ซ้ำ (ป้องกันการสแกนซ้ำ)
            if exclude_dir and exclude_dir in file_path.parents:
                continue
            if extensions and file_path.suffix.lower() not in extensions:
                continue
            if ignore_empty and file_path.stat().st_size == 0:
                continue
            valid_files.append(file_path)
        except (PermissionError, OSError):
            continue
    return valid_files

def scan_exact_duplicates(files: list):
    """โหมด 1: หาไฟล์ที่เหมือนกันทุกประการ (MD5 Hash)"""
    size_map = defaultdict(list)
    for f in files:
        try:
            size_map[f.stat().st_size].append(f)
        except (PermissionError, OSError):
            continue

    potential_dups = {size: paths for size, paths in size_map.items() if len(paths) > 1}
    hash_map = defaultdict(list)
    total_files = sum(len(paths) for paths in potential_dups.values())
    
    progress_bar = st.progress(0, text="กำลังตรวจสอบเนื้อหาไฟล์...")
    processed = 0

    for size, paths in potential_dups.items():
        for path in paths:
            try:
                file_hash = get_file_hash(path)
                hash_map[f"{size}_{file_hash}"].append(path)
            except (PermissionError, OSError):
                pass
            processed += 1
            if total_files > 0:
                progress_bar.progress(processed / total_files, text=f"ตรวจสอบแล้ว {processed}/{total_files} ไฟล์")

    progress_bar.empty()
    return [paths for paths in hash_map.values() if len(paths) > 1]

def scan_similar_images(files: list, threshold: int):
    """โหมด 2: หารูปภาพที่คล้ายกัน (Perceptual Hash)"""
    img_files = [f for f in files if f.suffix.lower() in IMAGE_EXTS]
    total = len(img_files)
    if total == 0:
        return []

    progress_bar = st.progress(0, text="กำลังวิเคราะห์ลักษณะรูปภาพ...")
    hashes = []

    for idx, path in enumerate(img_files):
        try:
            with Image.open(path) as img:
                phash = imagehash.phash(img)
                hashes.append((path, phash))
        except Exception:
            pass
        progress_bar.progress((idx + 1) / total, text=f"วิเคราะห์รูปภาพ {idx + 1}/{total} รูป")

    progress_bar.empty()

    visited = set()
    groups = []

    for i in range(len(hashes)):
        if i in visited:
            continue
        path_i, hash_i = hashes[i]
        current_group = [path_i]
        visited.add(i)

        for j in range(i + 1, len(hashes)):
            if j in visited:
                continue
            path_j, hash_j = hashes[j]
            if (hash_i - hash_j) <= threshold:
                current_group.append(path_j)
                visited.add(j)

        if len(current_group) > 1:
            groups.append(current_group)

    return groups

def move_to_separate_folder(src_path: Path, target_base_dir: Path, group_idx: int):
    """ย้ายไฟล์ไปยังโฟลเดอร์แยก โดยจัดเป็นโฟลเดอร์ย่อยตามกลุ่ม และป้องกันชื่อไฟล์ซ้ำ"""
    group_folder = target_base_dir / f"Group_{group_idx:03d}"
    group_folder.mkdir(parents=True, exist_ok=True)
    
    dest_path = group_folder / src_path.name
    counter = 1
    while dest_path.exists():
        dest_path = group_folder / f"{src_path.stem}_{counter}{src_path.suffix}"
        counter += 1
        
    shutil.move(str(src_path), str(dest_path))

def process_single_file(file_path: Path, action_mode: str, target_folder: str, group_idx: int):
    """จัดการไฟล์เดี่ยวตามโหมดที่เลือก (ลงถังขยะ หรือ ย้ายเข้าโฟลเดอร์)"""
    if "ถังขยะ" in action_mode:
        send2trash(str(file_path))
    else:
        move_to_separate_folder(file_path, Path(target_folder), group_idx)

# --- ส่วนหน้าจอ UI ---
st.title("🗂️ ระบบตรวจสอบและจัดการไฟล์ซ้ำ & รูปภาพคล้ายกัน")
st.caption("เก็บไฟล์ต้นฉบับ/ไฟล์ที่ชัดที่สุดไว้ให้อัตโนมัติ พร้อมตัวเลือกย้ายลงถังขยะหรือคัดแยกเข้าโฟลเดอร์")

with st.sidebar:
    st.header("1️⃣ ตั้งค่าการสแกน")
    scan_mode = st.radio(
        "เลือกโหมดการตรวจสอบ",
        ["📄 ไฟล์ซ้ำทุกประเภท (เนื้อหาตรงกัน 100%)", "🖼️ รูปภาพที่คล้ายกัน (ต่างขนาด/ความละเอียด)"]
    )

    folder_input = st.text_input(
        "ที่อยู่โฟลเดอร์ต้นทาง (Folder Path)",
        value=str(Path.home() / "Pictures"),
        help="คัดลอก Path ของโฟลเดอร์ที่ต้องการสแกนมาวาง เช่น D:\\Photos"
    )
    include_sub = st.checkbox("สแกนโฟลเดอร์ย่อยทั้งหมด (Subfolders)", value=True)
    ignore_zero = st.checkbox("ข้ามไฟล์ว่างเปล่า (0 Bytes)", value=True)

    if "รูปภาพที่คล้ายกัน" in scan_mode:
        similarity_threshold = st.slider(
            "ระดับความคล้ายคลึง (ยิ่งน้อยยิ่งต้องเหมือนกันมาก)",
            min_value=0,
            max_value=12,
            value=4,
            help="0 = เหมือนกันเป๊ะ | 4-6 = รูปเดียวกันแต่ปรับแสง/ครอปเล็กน้อย | 8+ = มุมกล้องใกล้เคียงกัน"
        )
        ext_filter = ""
    else:
        ext_filter = st.text_input(
            "กรองนามสกุลไฟล์ (เว้นว่าง = ทุกไฟล์)",
            placeholder="เช่น .jpg, .png, .pdf, .mp4"
        )

    st.divider()
    st.header("2️⃣ วิธีจัดการไฟล์ซ้ำ")
    action_mode = st.radio(
        "เมื่อกดย้ายไฟล์ซ้ำ ให้ทำอย่างไร?",
        ["♻️ ย้ายลงถังขยะ (Recycle Bin)", "📁 ย้ายไปรวมไว้ในโฟลเดอร์แยกต่างหาก"]
    )

    default_quarantine = str(Path(folder_input) / "_Duplicate_Files") if folder_input else ""
    target_folder_input = ""
    if "โฟลเดอร์แยก" in action_mode:
        target_folder_input = st.text_input(
            "โฟลเดอร์ปลายทางสำหรับเก็บไฟล์ซ้ำ",
            value=default_quarantine,
            help="ระบบจะสร้างโฟลเดอร์นี้ให้อัตโนมัติหากยังไม่มี"
        )

    st.divider()
    scan_btn = st.button("🔍 เริ่มสแกน", type="primary", use_container_width=True)

if "dup_groups" not in st.session_state:
    st.session_state.dup_groups = None
if "last_mode" not in st.session_state:
    st.session_state.last_mode = ""

if scan_btn:
    if not folder_input or not os.path.isdir(folder_input):
        st.error("❌ ไม่พบโฟลเดอร์ต้นทางที่ระบุ กรุณาตรวจสอบ Path อีกครั้ง")
    else:
        ext_list = [e.strip().lower() if e.strip().startswith(".") else f".{e.strip().lower()}" 
                    for e in ext_filter.split(",") if e.strip()]
        exclude_path = Path(target_folder_input) if target_folder_input else None
        
        with st.spinner("กำลังรวบรวมรายชื่อไฟล์..."):
            all_files = get_files(folder_input, include_sub, ignore_zero, ext_list, exclude_path)
            if "รูปภาพที่คล้ายกัน" in scan_mode:
                st.session_state.dup_groups = scan_similar_images(all_files, similarity_threshold)
            else:
                st.session_state.dup_groups = scan_exact_duplicates(all_files)
            st.session_state.last_mode = scan_mode

# --- แสดงผลลัพธ์ ---
dup_groups = st.session_state.dup_groups

if dup_groups is not None:
    active_groups = []
    for group in dup_groups:
        existing = [p for p in group if p.exists()]
        if len(existing) > 1:
            active_groups.append(existing)

    if len(active_groups) == 0:
        st.success("🎉 ยอดเยี่ยม! ไม่พบไฟล์ซ้ำหรือรูปภาพที่คล้ายกันตามเงื่อนไขที่กำหนด")
    else:
        is_similar_mode = "รูปภาพที่คล้ายกัน" in st.session_state.last_mode
        
        # เรียงลำดับไฟล์ในแต่ละกลุ่มก่อน เพื่อคำนวณพื้นที่ประหยัดได้อย่างแม่นยำ
        sorted_active_groups = []
        wasted_space = 0
        for paths in active_groups:
            if is_similar_mode:
                p_sorted = sorted(paths, key=lambda p: p.stat().st_size, reverse=True)
            else:
                p_sorted = sorted(paths, key=lambda p: p.stat().st_mtime)
            sorted_active_groups.append(p_sorted)
            wasted_space += sum(p.stat().st_size for p in p_sorted[1:])

        total_groups = len(sorted_active_groups)
        total_dup_files = sum(len(g) - 1 for g in sorted_active_groups)

        # แถบสรุปผลและปุ่มจัดการทั้งหมดในคลิกเดียว
        col1, col2, col3, col4 = st.columns([2, 2, 2.5, 3.5])
        col1.metric("พบทั้งหมด", f"{total_groups} กลุ่ม")
        col2.metric("ไฟล์ส่วนเกิน", f"{total_dup_files} ไฟล์")
        col3.metric("ขนาดไฟล์ส่วนเกินรวม", format_size(wasted_space))

        is_trash = "ถังขยะ" in action_mode
        bulk_btn_label = (
            f"♻️ ย้ายไฟล์ซ้ำทั้งหมด ({total_dup_files} ไฟล์) ลงถังขยะ"
            if is_trash else
            f"📁 ย้ายไฟล์ซ้ำทั้งหมด ({total_dup_files} ไฟล์) ไปโฟลเดอร์แยก"
        )

        with col4:
            st.write("")  # จัดตำแหน่งให้ตรงกับ Metric
            if st.button(bulk_btn_label, type="primary", use_container_width=True):
if not is_trash and not target_folder_input.strip():
st.error("❌ กรุณาระบุโฟลเดอร์ปลายทางในแถบด้านซ้ายก่อน")
else:
success_count = 0
error_count = 0
progress = st.progress(0, text="กำลังย้ายไฟล์ซ้ำ...")
for g_idx, p_sorted in enumerate(sorted_active_groups, start=1):
# ข้าม index 0 (ไฟล์ต้นฉบับ/ชัดที่สุด) และย้ายตั้งแต่ index 1 เป็นต้นไป
for dup_file in p_sorted[1:]:
try:
if dup_file.exists():
process_single_file(dup_file, action_mode, target_folder_input, g_idx)
success_count += 1
except Exception:
error_count += 1
total_processed = success_count + error_count
if total_dup_files > 0:
progress.progress(min(total_processed / total_dup_files, 1.0))
progress.empty()
if error_count == 0:
st.toast(f"✅ ย้ายไฟล์ซ้ำสำเร็จทั้งหมด {success_count} ไฟล์!")
else:
st.warning(f"ย้ายสำเร็จ {success_count} ไฟล์, ล้มเหลว {error_count} ไฟล์")
st.rerun()
st.info("💡 ระบบป้องกันการลบผิด: ในทุกกลุ่ม ระบบจะเก็บไฟล์รายการแรก (⭐ ชัดสุด/ใหญ่สุด หรือ 🟢 ต้นฉบับเก่าสุด) ไว้ให้เสมอ และจะย้ายเฉพาะไฟล์ส่วนเกินรายการที่ 2 เป็นต้นไป")
st.divider()
# แสดงรายละเอียดทีละกลุ่ม
for idx, paths_sorted in enumerate(sorted_active_groups, start=1):
with st.expander(f"กลุ่มที่ {idx}: {paths_sorted[0].name} (พบ {len(paths_sorted)} ไฟล์)", expanded=True):
if paths_sorted[0].suffix.lower() in IMAGE_EXTS:
img_cols = st.columns(min(len(paths_sorted), 4))
for i, p in enumerate(paths_sorted):
with img_cols[i % 4]:
try:
with Image.open(p) as im:
w, h = im.size
st.image(str(p), use_container_width=True)
label = "⭐ เก็บไว้ (ชัดสุด)" if (is_similar_mode and i == 0) else ("🟢 เก็บไว้ (ต้นฉบับ)" if i == 0 else f"🟠 ส่วนเกิน #{i}")
st.caption(f"{label}\n{p.name}\n{w}x{h} px ({format_size(p.stat().st_size)})")
except Exception:
pass
st.markdown("---")
for file_idx, p in enumerate(paths_sorted):
c1, c2, c3 = st.columns([6, 2.5, 1.8])
mod_time = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
file_size_str = format_size(p.stat().st_size)
if file_idx == 0:
badge = "⭐ เก็บไว้ (ชัดสุด/ใหญ่สุด)" if is_similar_mode else "🟢 เก็บไว้ (ต้นฉบับเก่าสุด)"
else:
badge = "🟠 ไฟล์ซ้ำ/ส่วนเกิน"
c1.markdown(f"{badge} : {p}")
c2.caption(f"ขนาด: {file_size_str} | {mod_time}")
btn_text = "♻️ ลงถังขยะ" if is_trash else "📁 ย้ายเข้าโฟลเดอร์"
if c3.button(btn_text, key=f"act_{idx}{file_idx}{p.name}"):
if not is_trash and not target_folder_input.strip():
st.error("กรุณาระบุโฟลเดอร์ปลายทางด้านซ้าย")
else:
try:
process_single_file(p, action_mode, target_folder_input, idx)
st.toast(f"จัดการไฟล์ {p.name} เรียบร้อยแล้ว")
st.rerun()
except Exception as e:
st.error(f"ดำเนินการไม่สำเร็จ: {e}")