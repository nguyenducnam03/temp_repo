#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#

import copy
import re
from io import BytesIO, StringIO
from xpinyin import Pinyin
import numpy as np
import pandas as pd
# from openpyxl import load_workbook, Workbook
from dateutil.parser import parse as datetime_parse

from api.db.services.knowledgebase_service import KnowledgebaseService
from deepdoc.parser.utils import get_text
from rag.nlp import rag_tokenizer, tokenize
from deepdoc.parser import ExcelParser

## Chunking table files
from openpyxl import load_workbook
from typing import List
import csv

# Optional import for HTML parsing
try:
    from bs4 import BeautifulSoup
    HAS_BEAUTIFULSOUP = True
except ImportError:
    HAS_BEAUTIFULSOUP = False

class Excel(ExcelParser):
    def __call__(self, fnm, binary=None, from_page=0,
                 to_page=10000000000, callback=None):
        if not binary:
            wb = Excel._load_excel_to_workbook(fnm)
        else:
            wb = Excel._load_excel_to_workbook(BytesIO(binary))
        total = 0
        for sheetname in wb.sheetnames:
            total += len(list(wb[sheetname].rows))

        res, fails, done = [], [], 0
        rn = 0
        for sheetname in wb.sheetnames:
            ws = wb[sheetname]
            rows = list(ws.rows)
            if not rows:
                continue
            headers = [cell.value for cell in rows[0]]
            missed = set([i for i, h in enumerate(headers) if h is None])
            headers = [
                cell.value for i,
                cell in enumerate(
                    rows[0]) if i not in missed]
            if not headers:
                continue
            data = []
            for i, r in enumerate(rows[1:]):
                rn += 1
                if rn - 1 < from_page:
                    continue
                if rn - 1 >= to_page:
                    break
                row = [
                    cell.value for ii,
                    cell in enumerate(r) if ii not in missed]
                if len(row) != len(headers):
                    fails.append(str(i))
                    continue
                data.append(row)
                done += 1
            if np.array(data).size == 0:
                continue
            res.append(pd.DataFrame(np.array(data), columns=headers))

        callback(0.3, ("Extract records: {}~{}".format(from_page + 1, min(to_page, from_page + rn)) + (
            f"{len(fails)} failure, line: %s..." % (",".join(fails[:3])) if fails else "")))
        return res


def trans_datatime(s):
    try:
        return datetime_parse(s.strip()).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        pass


def trans_bool(s):
    if re.match(r"(true|yes|是|\*|✓|✔|☑|✅|√)$",
                str(s).strip(), flags=re.IGNORECASE):
        return "yes"
    if re.match(r"(false|no|否|⍻|×)$", str(s).strip(), flags=re.IGNORECASE):
        return "no"


def column_data_type(arr):
    arr = list(arr)
    counts = {"int": 0, "float": 0, "text": 0, "datetime": 0, "bool": 0}
    trans = {t: f for f, t in
             [(int, "int"), (float, "float"), (trans_datatime, "datetime"), (trans_bool, "bool"), (str, "text")]}
    for a in arr:
        if a is None:
            continue
        if re.match(r"[+-]?[0-9]{,19}(\.0+)?$", str(a).replace("%%", "")):
            counts["int"] += 1
        elif re.match(r"[+-]?[0-9.]{,19}$", str(a).replace("%%", "")):
            counts["float"] += 1
        elif re.match(r"(true|yes|是|\*|✓|✔|☑|✅|√|false|no|否|⍻|×)$", str(a), flags=re.IGNORECASE):
            counts["bool"] += 1
        elif trans_datatime(str(a)):
            counts["datetime"] += 1
        else:
            counts["text"] += 1
    counts = sorted(counts.items(), key=lambda x: x[1] * -1)
    ty = counts[0][0]
    for i in range(len(arr)):
        if arr[i] is None:
            continue
        try:
            arr[i] = trans[ty](str(arr[i]))
        except Exception:
            arr[i] = None
    # if ty == "text":
    #    if len(arr) > 128 and uni / len(arr) < 0.1:
    #        ty = "keyword"
    return arr, ty


def chunk_original(filename, binary=None, from_page=0, to_page=10000000000,
          lang="Chinese", callback=None, **kwargs):
    """
        Excel and csv(txt) format files are supported.
        For csv or txt file, the delimiter between columns is TAB.
        The first line must be column headers.
        Column headers must be meaningful terms inorder to make our NLP model understanding.
        It's good to enumerate some synonyms using slash '/' to separate, and even better to
        enumerate values using brackets like 'gender/sex(male, female)'.
        Here are some examples for headers:
            1. supplier/vendor\tcolor(yellow, red, brown)\tgender/sex(male, female)\tsize(M,L,XL,XXL)
            2. 姓名/名字\t电话/手机/微信\t最高学历（高中，职高，硕士，本科，博士，初中，中技，中专，专科，专升本，MPA，MBA，EMBA）

        Every row in table will be treated as a chunk.
    """

    # Add command chunking table
    print("[chunk original] Start chunking file in chunk table.py:", filename)
    if re.search(r"\.xlsx?$", filename, re.IGNORECASE):
        callback(0.1, "Start to parse.")
        excel_parser = Excel()
        dfs = excel_parser(
            filename,
            binary,
            from_page=from_page,
            to_page=to_page,
            callback=callback)
    elif re.search(r"\.(txt|csv)$", filename, re.IGNORECASE):
        callback(0.1, "Start to parse.")
        txt = get_text(filename, binary)
        lines = txt.split("\n")
        fails = []
        headers = lines[0].split(kwargs.get("delimiter", "\t"))
        rows = []
        for i, line in enumerate(lines[1:]):
            if i < from_page:
                continue
            if i >= to_page:
                break
            row = [field for field in line.split(kwargs.get("delimiter", "\t"))]
            if len(row) != len(headers):
                fails.append(str(i))
                continue
            rows.append(row)

        callback(0.3, ("Extract records: {}~{}".format(from_page, min(len(lines), to_page)) + (
            f"{len(fails)} failure, line: %s..." % (",".join(fails[:3])) if fails else "")))

        dfs = [pd.DataFrame(np.array(rows), columns=headers)]

    else:
        raise NotImplementedError(
            "file type not supported yet(excel, text, csv supported)")

    res = []
    PY = Pinyin()
    fieds_map = {
        "text": "_tks",
        "int": "_long",
        "keyword": "_kwd",
        "float": "_flt",
        "datetime": "_dt",
        "bool": "_kwd"}
    for df in dfs:
        for n in ["id", "_id", "index", "idx"]:
            if n in df.columns:
                del df[n]
        clmns = df.columns.values
        txts = list(copy.deepcopy(clmns))
        py_clmns = [
            PY.get_pinyins(
                re.sub(
                    r"(/.*|（[^（）]+?）|\([^()]+?\))",
                    "",
                    str(n)),
                '_')[0] for n in clmns]
        clmn_tys = []
        for j in range(len(clmns)):
            cln, ty = column_data_type(df[clmns[j]])
            clmn_tys.append(ty)
            df[clmns[j]] = cln
            if ty == "text":
                txts.extend([str(c) for c in cln if c])
        clmns_map = [(py_clmns[i].lower() + fieds_map[clmn_tys[i]], str(clmns[i]).replace("_", " "))
                     for i in range(len(clmns))]

        eng = lang.lower() == "english"  # is_english(txts)
        for ii, row in df.iterrows():
            d = {
                "docnm_kwd": filename,
                "title_tks": rag_tokenizer.tokenize(re.sub(r"\.[a-zA-Z]+$", "", filename))
            }
            row_txt = []
            for j in range(len(clmns)):
                if row[clmns[j]] is None:
                    continue
                if not str(row[clmns[j]]):
                    continue
                if not isinstance(row[clmns[j]], pd.Series) and pd.isna(row[clmns[j]]):
                    continue
                fld = clmns_map[j][0]
                d[fld] = row[clmns[j]] if clmn_tys[j] != "text" else rag_tokenizer.tokenize(
                    row[clmns[j]])
                row_txt.append("{}:{}".format(clmns[j], row[clmns[j]]))
            if not row_txt:
                continue
            tokenize(d, "; ".join(row_txt), eng)
            res.append(d)

        KnowledgebaseService.update_parser_config(
            kwargs["kb_id"], {"field_map": {k: v for k, v in clmns_map}})
    callback(0.35, "")

    print(f"[chunk original] Finished chunking file in chunk table.py: {filename}")
    print(f"[chunk original] Total chunks created: {len(res)}, result here: {res[:3]}...")  # Debugging output

    return res

# Process multirow chunks
EMPTY_THRESHOLD = 0.2

# === Header detection ===
def detect_xlsx_header_rows(sheet, max_scan_rows=10, empty_threshold=EMPTY_THRESHOLD):
    rows = list(sheet.iter_rows(values_only=True))[:max_scan_rows]
    merged_ranges = sheet.merged_cells.ranges

    def is_merged(row_idx):
        for rng in merged_ranges:
            if rng.min_row - 1 <= row_idx <= rng.max_row - 1:
                return True
        return False

    header_count = 1
    for i in range(1, len(rows)):
        row = rows[i]
        total_cells = len(row)
        if total_cells == 0:
            break

        types = [type(cell) for cell in row if cell is not None]
        str_or_none_ratio = sum(isinstance(cell, str) or cell is None for cell in row) / total_cells
        empty_ratio = sum(cell is None for cell in row) / total_cells

        if not all(isinstance(cell, str) or cell is None for cell in row) and not is_merged(i):
            break
        if is_merged(i) or empty_ratio >= empty_threshold:
            header_count += 1
            continue
        if str_or_none_ratio < 1.0:
            break
        break

    return header_count

def detect_csv_header_rows(filepath, max_scan_rows=10, empty_threshold=EMPTY_THRESHOLD):
    with open(filepath, newline='', encoding='utf-8') as f:
        reader = csv.reader(f)
        rows = [row for _, row in zip(range(max_scan_rows), reader)]

    def is_all_str_or_none(row):
        return all(cell == '' or isinstance(cell, str) for cell in row)

    header_count = 1
    for i in range(1, len(rows)):
        row = rows[i]
        total = len(row)
        empty = sum(1 for cell in row if not cell)
        empty_ratio = empty / total if total > 0 else 1

        if not is_all_str_or_none(row):
            break
        if empty_ratio >= empty_threshold:
            header_count += 1
            continue
        break

    return header_count

def detect_csv_header_rows_from_lines(lines, max_scan_rows=10, empty_threshold=EMPTY_THRESHOLD):
    rows = []
    for i, line in enumerate(lines[:max_scan_rows]):
        if line.strip():  # Skip empty lines
            rows.append([cell.strip() for cell in line.split('\t')])  # Assuming tab-separated
    
    if not rows:
        return 1

    def is_all_str_or_none(row):
        return all(cell == '' or isinstance(cell, str) for cell in row)

    header_count = 1
    for i in range(1, len(rows)):
        row = rows[i]
        total = len(row)
        empty = sum(1 for cell in row if not cell)
        empty_ratio = empty / total if total > 0 else 1

        if not is_all_str_or_none(row):
            break
        if empty_ratio >= empty_threshold:
            header_count += 1
            continue
        break

    return header_count

# === Header flattening ===
def flatten_excel_headers(sheet, header_rows: int):
    """
    Trả về (flattened_headers, data_rows) từ sheet và số dòng header đã detect.
    Nếu ô header merge nhiều cột → lặp lại giá trị cho các cột bị ảnh hưởng.
    """
    rows = list(sheet.iter_rows(values_only=True))
    header_part = rows[:header_rows]
    data_part = rows[header_rows:]

    max_cols = max(len(r) for r in header_part)

    # Trước tiên chuẩn hóa: convert về chuỗi và pad cho đủ số cột
    norm_headers = []
    for row in header_part:
        norm_row = [
            str(cell).strip() if cell is not None else ""
            for cell in list(row) + [""] * (max_cols - len(row))
        ]
        norm_headers.append(norm_row)

    # Propagate giá trị merged cells sang các cột bị ảnh hưởng (theo chiều ngang)
    for rng in sheet.merged_cells.ranges:
        if rng.min_row <= header_rows:
            row_idx = rng.min_row - 1
            col_start = rng.min_col - 1
            col_end = rng.max_col
            value = norm_headers[row_idx][col_start]
            for col in range(col_start, col_end):
                norm_headers[row_idx][col] = value

    # Bây giờ ghép tên cột
    flattened_headers = []
    for col_idx in range(max_cols):
        parts = [norm_headers[row_idx][col_idx] for row_idx in range(header_rows)]
        combined = "_".join([p for p in parts if p])
        if not combined:
            combined = f"unnamed_{col_idx}"
        flattened_headers.append(combined)

    # Convert data_part to List[List[str]] format that chunk_flattened_records expects
    converted_data_rows = []
    for row in data_part:
        # Convert each cell to string and pad to max_cols length
        str_row = [
            str(cell) if cell is not None else ""
            for cell in list(row) + [None] * (max_cols - len(row))
        ]
        converted_data_rows.append(str_row)

    return flattened_headers, converted_data_rows

def flatten_csv_headers(filepath: str, header_rows: int):
    with open(filepath, newline='', encoding='utf-8') as f:
        reader = csv.reader(f)
        rows = [row for row in reader]

    header_part = rows[:header_rows]
    data_part = rows[header_rows:]
    max_cols = max(len(r) for r in header_part)

    norm_headers = [[cell.strip() if cell else "" for cell in row + [""] * (max_cols - len(row))] for row in header_part]

    flattened_headers = []
    for col_idx in range(max_cols):
        parts = [norm_headers[row_idx][col_idx] for row_idx in range(header_rows)]
        combined = "_".join([p for p in parts if p])
        flattened_headers.append(combined if combined else f"unnamed_{col_idx}")

    return flattened_headers, data_part

def flatten_csv_headers_from_lines(lines, header_rows: int):
    rows = []
    for line in lines:
        if line.strip():  # Skip empty lines
            rows.append([cell.strip() for cell in line.split('\t')])  # Assuming tab-separated

    if not rows:
        return [], []

    header_part = rows[:header_rows]
    data_part = rows[header_rows:]
    
    if not header_part:
        return [], data_part
        
    max_cols = max(len(r) for r in header_part)

    norm_headers = [[cell.strip() if cell else "" for cell in row + [""] * (max_cols - len(row))] for row in header_part]

    flattened_headers = []
    for col_idx in range(max_cols):
        parts = [norm_headers[row_idx][col_idx] for row_idx in range(header_rows)]
        combined = "_".join([p for p in parts if p])
        flattened_headers.append(combined if combined else f"unnamed_{col_idx}")

    return flattened_headers, data_part

# === Chunking ===
def chunk_flattened_records(headers: List[str], data_rows: List[List[str]], records_per_chunk: int = 1, overlap: int = 0) -> List[pd.DataFrame]:
    assert records_per_chunk > 0
    assert overlap >= 0 and overlap < records_per_chunk

    chunks = []
    step = records_per_chunk - overlap

    for i in range(0, len(data_rows), step):
        chunk_rows = data_rows[i:i + records_per_chunk]
        df = pd.DataFrame(chunk_rows, columns=headers)
        chunks.append(df)

    return chunks

# === Final processing ===
def process_multirow_chunks(dfs: List[pd.DataFrame], filename: str, lang: str, callback, kb_id):
    # Add command chunking table
    print("[chunk multirow] Start chunking file in chunk table.py:", filename)
    res = []
    PY = Pinyin()
    fieds_map = {"text": "_tks", "int": "_long", "keyword": "_kwd", "float": "_flt", "datetime": "_dt", "bool": "_kwd"}

    for df in dfs:
        # print(f"[chunk table multirow] Processing DataFrame with {len(df)} rows and {len(df.columns)} columns")
        # print(f"df details: {df.head()}")
        for n in ["id", "_id", "index", "idx"]:
            if n in df.columns:
                del df[n]

        clmns = df.columns.values
        txts = list(copy.deepcopy(clmns))
        py_clmns = [PY.get_pinyins(re.sub(r"(/.*|（[^（）]+?）|\([^()]+?\))", "", str(n)), '_')[0] for n in clmns]

        clmn_tys = []
        for j in range(len(clmns)):
            cln, ty = column_data_type(df[clmns[j]])
            clmn_tys.append(ty)
            df[clmns[j]] = cln
            if ty == "text":
                txts.extend([str(c) for c in cln if c])

        clmns_map = [(py_clmns[i].lower() + fieds_map[clmn_tys[i]], str(clmns[i]).replace("_", " ")) for i in range(len(clmns))]
        eng = lang.lower() == "english"

        d = {
            "docnm_kwd": filename,
            "title_tks": rag_tokenizer.tokenize(re.sub(r"\.[a-zA-Z]+$", "", filename))
        }

        row_txt = []
        for i in range(len(clmns)):
            col_name = clmns[i]
            values = df[col_name].dropna().tolist()
            if not values:
                continue

            field_key = clmns_map[i][0]

            if clmn_tys[i] == "text":
                # Join all values with space and then tokenize the combined string
                combined_text = " ".join(str(val) for val in values if val)
                if combined_text:
                    d[field_key] = rag_tokenizer.tokenize(combined_text)
            else:
                d[field_key] = values

            # For row_txt, show the values in a more readable format
            if len(values) == 1:
                row_txt.append(f"{col_name}:{values[0]}")
            else:
                row_txt.append(f"{col_name}:{values}")

        if not row_txt:
            continue

        # Debug: Show the text content that will be displayed in the UI
        formatted_text = "; ".join(row_txt)
        print(f"[process_multirow_chunks] 📝 Generated text for UI display:")
        print(f"[process_multirow_chunks]   Text content: {formatted_text[:200]}...")
        print(f"[process_multirow_chunks]   Full length: {len(formatted_text)} characters")
        print(f"[process_multirow_chunks] 🎯 FINAL CHUNK DATA - This will appear in Knowledge Base UI:")
        print(f"[process_multirow_chunks]   📄 Source file: {filename}")
        print(f"[process_multirow_chunks]   🔤 Language: {lang}")
        print(f"[process_multirow_chunks]   📊 DataFrame shape: {df.shape}")
        print(f"[process_multirow_chunks]   📝 Generated text (FULL): {formatted_text}")
        print(f"[process_multirow_chunks]   🏷️  Column mapping: {dict(clmns_map)}")
        print(f"[process_multirow_chunks]   📋 Field data structure before tokenization:")
        for key, value in d.items():
            if key not in ['docnm_kwd', 'title_tks']:
                print(f"[process_multirow_chunks]     {key}: {value}")
        print(f"[process_multirow_chunks] {'-'*80}")

        tokenize(d, formatted_text, eng)
        
        print(f"[process_multirow_chunks] ✅ AFTER TOKENIZATION - Final chunk ready for UI:")
        print(f"[process_multirow_chunks]   📝 Tokenized content length: {len(d.get('content_ltks', []))} tokens")
        if 'content_ltks' in d:
            tokens_preview = ' '.join(d['content_ltks'][:20])  # First 20 tokens
            print(f"[process_multirow_chunks]   🔤 Token preview: {tokens_preview}...")
        print(f"[process_multirow_chunks]   📊 Full chunk data keys: {list(d.keys())}")
        print(f"[process_multirow_chunks] {'-'*80}")
        
        res.append(d)

        if kb_id:
            KnowledgebaseService.update_parser_config(kb_id, {"field_map": {k: v for k, v in clmns_map}})

    if callback:
        callback(0.35, "")
    
    print(f"[chunk table multirow] Finished chunking file in chunk table.py: {filename}")
    print(f"[chunk table multirow] Total chunks created: {len(res)}, result here: {res[:3]}...")  # Debugging output

    return res

# === Main function ===
def chunk_table(filename, binary=None, records_per_chunk=1, overlap=0, lang="Chinese", callback=None, kb_id=None):
    print("[chunk_table multirow] Start processing:", filename)
    print(f"[chunk_table multirow] Binary data provided: {binary is not None}")
    print(f"[chunk_table multirow] Records per chunk (raw): {records_per_chunk} (type: {type(records_per_chunk)})")
    print(f"[chunk_table multirow] Overlap (raw): {overlap} (type: {type(overlap)})")
    
    # Convert parameters to integers to avoid string comparison errors
    try:
        records_per_chunk = int(records_per_chunk) if records_per_chunk is not None else 1
        overlap = int(overlap) if overlap is not None else 0
    except (ValueError, TypeError) as e:
        print(f"[chunk_table multirow] ⚠️  Error converting parameters to int: {e}")
        print(f"[chunk_table multirow] Using defaults: records_per_chunk=1, overlap=0")
        records_per_chunk = 1
        overlap = 0
    
    print(f"[chunk_table multirow] Records per chunk (converted): {records_per_chunk}, Overlap (converted): {overlap}")
    
    # Validate initial parameters
    original_records = records_per_chunk
    original_overlap = overlap
    
    records_per_chunk = max(1, min(records_per_chunk, 1000))  # Clamp between 1 and 1000
    overlap = max(0, min(overlap, records_per_chunk - 1))     # Overlap can't be >= chunk size
    
    if records_per_chunk != original_records:
        print(f"[chunk_table multirow] WARNING: records_per_chunk adjusted from {original_records} to {records_per_chunk} (max: 1000)")
    if overlap != original_overlap:
        print(f"[chunk_table multirow] WARNING: overlap adjusted from {original_overlap} to {overlap} (must be < records_per_chunk)")
    
    if filename.endswith(".xlsx"):
        if binary:
            print("[chunk_table multirow] Loading Excel from binary data")
            wb = load_workbook(BytesIO(binary))
        else:
            print("[chunk_table multirow] Loading Excel from file path")
            wb = load_workbook(filename)
        sheet = wb.active
        header_rows = detect_xlsx_header_rows(sheet)
        headers, data_rows = flatten_excel_headers(sheet, header_rows)
    elif filename.endswith(".csv"):
        if binary:
            print("[chunk_table multirow] Processing CSV from binary data")
            # Use get_text to handl ebinary data for CSV
            txt = get_text(filename, binary)
            lines = txt.split("\n")
            print(f"[chunk_table multirow] Got {len(lines)} lines from binary data")
            header_rows = detect_csv_header_rows_from_lines(lines)
            headers, data_rows = flatten_csv_headers_from_lines(lines, header_rows)
        else:
            print("[chunk_table multirow] Processing CSV from file path")
            header_rows = detect_csv_header_rows(filename)
            headers, data_rows = flatten_csv_headers(filename, header_rows)
    else:
        raise NotImplementedError("Only .xlsx and .csv files are supported")

    print(f"[chunk_table multirow] Headers: {headers}")
    print(f"[chunk_table multirow] Data rows count: {len(data_rows)}")
    
    # Final validation against actual table size
    max_rows = len(data_rows)
    if max_rows == 0:
        print("[chunk_table multirow] WARNING: No data rows found in table")
        return []
    
    # Comprehensive validation with user-friendly messages
    print(f"[chunk_table multirow] Table analysis: {max_rows} data rows available")
    
    # Adjust chunk size if it's larger than the table
    original_records_final = records_per_chunk
    records_per_chunk = min(records_per_chunk, max_rows)
    
    if records_per_chunk != original_records_final:
        print(f"[chunk_table multirow] ⚠️  ADJUSTED: Chunk size reduced from {original_records_final} to {records_per_chunk}")
        print(f"[chunk_table multirow]     Reason: Table only has {max_rows} rows, cannot chunk larger than table size")
    
    # Re-validate overlap after chunk size adjustment
    original_overlap_final = overlap
    overlap = max(0, min(overlap, records_per_chunk - 1))
    
    if overlap != original_overlap_final:
        print(f"[chunk_table multirow] ⚠️  ADJUSTED: Overlap reduced from {original_overlap_final} to {overlap}")
        print(f"[chunk_table multirow]     Reason: Overlap must be less than chunk size ({records_per_chunk})")
    
    # Special case: if chunk size equals or exceeds table size, process as single chunk
    if records_per_chunk >= max_rows:
        print(f"[chunk_table multirow] ℹ️  OPTIMIZATION: Processing entire table as single chunk")
        print(f"[chunk_table multirow]     Chunk size ({records_per_chunk}) >= table size ({max_rows})")
        overlap = 0  # No overlap needed for single chunk
        if original_overlap_final > 0:
            print(f"[chunk_table multirow]     Overlap disabled for single-chunk processing")
    
    dfs = chunk_flattened_records(headers, data_rows, records_per_chunk, overlap)
    print(f"[chunk_table multirow] Created {len(dfs)} chunks")
    return process_multirow_chunks(dfs, filename, lang, callback, kb_id)

# Alias chunk to chunk_table for backward compatibility
def chunk(filename, binary=None, from_page=0, to_page=10000000000,
          lang="Chinese", callback=None, **kwargs):
    """
    Wrapper function that calls chunk_table instead of the original chunk function.
    This allows the task executor to use the new chunk_table function.
    """
    print("[chunk] Redirecting to chunk_table function")
    print(f"[chunk] kwargs received: {kwargs}")
    
    # Extract parser_config from kwargs
    parser_config = kwargs.get('parser_config', {})
    print(f"[chunk] parser_config: {parser_config}")
    
    # Extract parameters from parser_config, with defaults
    records_per_chunk = parser_config.get('records_per_chunk', 1)
    overlap = parser_config.get('overlap', 0)
    enable_multirow_chunking = parser_config.get('enable_multirow_chunking', False)
    kb_id = kwargs.get('kb_id')
    
    print(f"[chunk] Using records_per_chunk={records_per_chunk}, overlap={overlap}, enable_multirow_chunking={enable_multirow_chunking}")
    
    # Check if multi-row chunking is enabled or if records_per_chunk > 1
    if enable_multirow_chunking:
        return chunk_table(filename, binary=binary, records_per_chunk=records_per_chunk,
                           overlap=overlap, lang=lang, callback=callback, kb_id=kb_id)
    else:
        # Default style (single row per chunk)
        return chunk_original(filename, binary=binary, from_page=from_page, to_page=to_page,
                              lang=lang, callback=callback, records_per_chunk=records_per_chunk,
                              overlap=overlap, kb_id=kb_id)


# === DataFrame Processing Functions (No File I/O) ===
def process_dataframe_with_table_logic(df, filename="", lang="Chinese", parser_config=None, kb_id=None, callback=None):
    """
    Process a pandas DataFrame using table.py logic without any file operations.
    
    Args:
        df: pandas DataFrame to process
        filename: Name for metadata (no file operations)
        lang: Language for processing
        parser_config: Configuration dict
        kb_id: Knowledge base ID
        callback: Progress callback
        
    Returns:
        List of processed chunks
    """
    if parser_config is None:
        parser_config = {}
    
    records_per_chunk = parser_config.get('records_per_chunk', 1)
    overlap = parser_config.get('overlap', 0)
    enable_multirow_chunking = parser_config.get('enable_multirow_chunking', False)
    
    # Convert parameters to integers to avoid string comparison errors
    try:
        records_per_chunk = int(records_per_chunk) if records_per_chunk is not None else 1
        overlap = int(overlap) if overlap is not None else 0
    except (ValueError, TypeError) as e:
        print(f"[process_dataframe] ⚠️  Error converting parameters to int: {e}")
        print(f"[process_dataframe] Using defaults: records_per_chunk=1, overlap=0")
        records_per_chunk = 1
        overlap = 0
    
    # Early validation against DataFrame size
    max_rows = len(df)
    max_cols = len(df.columns)
    print(f"[process_dataframe] DataFrame shape: {df.shape} ({max_rows} rows, {max_cols} columns)")
    print(f"[process_dataframe] Original parameters: records_per_chunk={records_per_chunk}, overlap={overlap}, enable_multirow_chunking={enable_multirow_chunking}")
    
    # Validate parameters against actual DataFrame dimensions
    if max_rows == 0:
        print(f"[process_dataframe] ⚠️  WARNING: DataFrame is empty, returning empty list")
        return []
    
    # Adjust chunk size if it exceeds DataFrame size
    original_records = records_per_chunk
    records_per_chunk = min(records_per_chunk, max_rows)
    if records_per_chunk != original_records:
        print(f"[process_dataframe] ⚠️  ADJUSTED: records_per_chunk reduced from {original_records} to {records_per_chunk} (DataFrame only has {max_rows} rows)")
    
    # Adjust overlap if it's invalid
    original_overlap = overlap
    overlap = max(0, min(overlap, records_per_chunk - 1))
    if overlap != original_overlap:
        print(f"[process_dataframe] ⚠️  ADJUSTED: overlap reduced from {original_overlap} to {overlap} (must be < records_per_chunk={records_per_chunk})")
    
    print(f"[process_dataframe] Final parameters: records_per_chunk={records_per_chunk}, overlap={overlap}, enable_multirow_chunking={enable_multirow_chunking}")
    
    # Apply final clamp to 1000 max limit
    if records_per_chunk > 1000:
        print(f"[process_dataframe] ⚠️  CLAMPING: records_per_chunk reduced from {records_per_chunk} to 1000 (system limit)")
        records_per_chunk = 1000
        # Re-validate overlap after clamping
        if overlap >= records_per_chunk:
            overlap = records_per_chunk - 1
            print(f"[process_dataframe] ⚠️  RE-ADJUSTED: overlap reduced to {overlap} after chunk size clamping")
    
    # Special case: If chunk size >= table size, just process as single chunk
    if records_per_chunk >= max_rows:
        print(f"[process_dataframe] ℹ️  OPTIMIZATION: Processing entire DataFrame as single chunk")
        print(f"[process_dataframe]     Chunk size ({records_per_chunk}) >= table size ({max_rows})")
        enable_multirow_chunking = False
        records_per_chunk = max_rows
        if overlap > 0:
            overlap = 0
            print(f"[process_dataframe]     Overlap disabled for single-chunk processing")
    
    # Clean up the DataFrame
    df_clean = df.copy()
    for n in ["id", "_id", "index", "idx"]:
        if n in df_clean.columns:
            del df_clean[n]
    
    # Add detailed DataFrame debugging
    print(f"[process_dataframe] 🔍 DataFrame Analysis:")
    print(f"[process_dataframe]   Shape: {df_clean.shape} (rows: {len(df_clean)}, cols: {len(df_clean.columns)})")
    print(f"[process_dataframe]   Columns: {list(df_clean.columns)}")
    print(f"[process_dataframe] 📊 DataFrame preview (first 5 rows):")
    if len(df_clean) > 0:
        print(df_clean.head(5).to_string(index=True, max_cols=10, max_colwidth=40))
    else:
        print("   [Empty DataFrame]")
    
    print(f"[process_dataframe] 📝 Column data types and samples:")
    for i, col in enumerate(df_clean.columns):
        if len(df_clean) > 0:
            sample_val = df_clean[col].iloc[0] if pd.notna(df_clean[col].iloc[0]) else "NaN"
            null_count = df_clean[col].isnull().sum()
            print(f"  [{i+1}] {col}: {df_clean[col].dtype} | Sample: '{sample_val}' | Nulls: {null_count}/{len(df_clean)}")
        else:
            print(f"  [{i+1}] {col}: unknown (empty DataFrame)")
    print(f"[process_dataframe] {'-'*70}")
    
    # Get headers and convert to data rows
    headers = list(df_clean.columns)
    data_rows = []
    for _, row in df_clean.iterrows():
        data_rows.append([str(cell) if cell is not None else "" for cell in row])
    
    # Apply chunking logic
    if enable_multirow_chunking and records_per_chunk > 1:
        chunk_dfs = chunk_flattened_records(headers, data_rows, records_per_chunk, overlap)
        print(f"[process_dataframe] 📦 Created {len(chunk_dfs)} multi-row chunks")
        for i, chunk_df in enumerate(chunk_dfs[:3]):  # Show first 3 chunks
            print(f"[process_dataframe]   Chunk {i+1}: {chunk_df.shape} -> {len(chunk_df)} rows")
            if len(chunk_df) > 0:
                print(f"[process_dataframe]     Preview: {chunk_df.iloc[0].to_dict()}")
    else:
        chunk_dfs = [pd.DataFrame([row], columns=headers) for row in data_rows]
        print(f"[process_dataframe] 📦 Created {len(chunk_dfs)} single-row chunks")
        if len(chunk_dfs) > 0:
            print(f"[process_dataframe]   Sample chunk shape: {chunk_dfs[0].shape}")
            if len(chunk_dfs[0]) > 0:
                print(f"[process_dataframe]   Sample chunk data: {chunk_dfs[0].iloc[0].to_dict()}")
    
    # Process chunks using existing logic
    processed_chunks = process_multirow_chunks(
        chunk_dfs, 
        filename=filename, 
        lang=lang, 
        callback=callback,
        kb_id=kb_id
    )
    
    print(f"[process_dataframe] Generated {len(processed_chunks)} final chunks")
    return processed_chunks

# === PDF Tables Processing Function ===
def process_pdf_tables_with_advanced_chunking(tables, doc, lang="Chinese", parser_config=None, kb_id=None, callback=None):
    """
    Process PDF tables output using advanced table.py chunking logic.
    
    This function takes the 'tables' output from PDF processing:
    tables = [
        ((PIL_Image, '<table>...</table>'), [(page, x_min, x_max, y_min, y_max)]),
        ...
    ]
    
    And applies the same advanced chunking logic used for CSV/Excel files with:
    - enable_multirow_chunking
    - records_per_chunk
    - overlap
    
    Args:
        tables: List of table tuples from PDF processing
        doc: Document metadata dict 
        lang: Language for processing
        parser_config: Configuration dict with chunking parameters
        kb_id: Knowledge base ID
        callback: Progress callback
        
    Returns:
        List of processed chunks using table.py logic
    """
    if parser_config is None:
        parser_config = {}
    
    # Extract chunking parameters with validation
    records_per_chunk = parser_config.get('records_per_chunk', 1)
    overlap = parser_config.get('overlap', 0)
    enable_multirow_chunking = parser_config.get('enable_multirow_chunking', False)
    
    # Convert parameters to integers to avoid string comparison errors
    try:
        records_per_chunk = int(records_per_chunk) if records_per_chunk is not None else 1
        overlap = int(overlap) if overlap is not None else 0
    except (ValueError, TypeError) as e:
        print(f"[process_pdf_tables] ⚠️  Error converting parameters to int: {e}")
        print(f"[process_pdf_tables] Using defaults: records_per_chunk=1, overlap=0")
        records_per_chunk = 1
        overlap = 0
    
    # Validate and sanitize parameters
    original_records = records_per_chunk
    original_overlap = overlap
    
    records_per_chunk = max(1, min(records_per_chunk, 1000))  # Clamp between 1 and 1000
    overlap = max(0, min(overlap, records_per_chunk - 1))     # Overlap can't be >= chunk size
    
    print(f"[process_pdf_tables] Processing {len(tables)} PDF tables")
    print(f"[process_pdf_tables] records_per_chunk={records_per_chunk}, overlap={overlap}, enable_multirow_chunking={enable_multirow_chunking}")
    
    # Warn if values were adjusted
    if records_per_chunk != original_records:
        print(f"[process_pdf_tables] WARNING: records_per_chunk adjusted from {original_records} to {records_per_chunk} (max allowed: 1000)")
    if overlap != original_overlap:
        print(f"[process_pdf_tables] WARNING: overlap adjusted from {original_overlap} to {overlap} (must be < records_per_chunk)")
    
    all_chunks = []
    filename = doc.get("docnm_kwd", "unknown_pdf")
    
    for table_idx, table_data in enumerate(tables):
        try:
            # Extract table components
            (table_image, html_table), bbox_info = table_data
            
            print(f"[process_pdf_tables] Processing table {table_idx + 1}/{len(tables)}")
            print(f"[process_pdf_tables] 🔍 RAW PDF TABLE INPUT - Where Knowledge Base values originate:")
            print(f"[process_pdf_tables]   📄 Source: PDF processing pipeline -> table.py -> Knowledge Base UI")
            print(f"[process_pdf_tables]   📊 Table data structure: {type(table_data)}")
            print(f"[process_pdf_tables]   🖼️  Image component: {type(table_image)} ({'Available' if table_image else 'None'})")
            print(f"[process_pdf_tables]   📝 HTML table string length: {len(html_table)} characters")
            print(f"[process_pdf_tables]   📍 Bounding box info: {bbox_info}")
            print(f"[process_pdf_tables]   🎯 THIS HTML BECOMES YOUR KNOWLEDGE BASE CONTENT:")
            print(f"[process_pdf_tables]      HTML preview (first 500 chars): {html_table[:500]}...")
            if len(html_table) > 500:
                print(f"[process_pdf_tables]      HTML ending (last 200 chars): ...{html_table[-200:]}")
            print(f"[process_pdf_tables] {'-'*70}")
            
            # Parse HTML table to DataFrame
            df = parse_html_table_to_dataframe(html_table)
            
            if df is None or df.empty:
                print(f"[process_pdf_tables] ❌ Table {table_idx + 1} could not be parsed or is empty, skipping")
                continue
            
            print(f"[process_pdf_tables] ✅ Successfully parsed table {table_idx + 1}:")
            print(f"[process_pdf_tables]   📊 Dimensions: {len(df)} rows × {len(df.columns)} columns")
            print(f"[process_pdf_tables]   🏷️  Column names: {list(df.columns)}")
            print(f"[process_pdf_tables]   🔍 DataFrame shape: {df.shape}")
            print(f"[process_pdf_tables] � RAW DATAFRAME CONTENT - Direct conversion from HTML:")
            print(df.head(3).to_string(index=False, max_cols=10, max_colwidth=50))
            print(f"[process_pdf_tables] 📝 Column data types and samples:")
            for col in df.columns:
                sample = df[col].iloc[0] if len(df) > 0 else 'N/A'
                print(f"[process_pdf_tables]   • {col}: {df[col].dtype} → Sample: '{sample}'")
            print(f"[process_pdf_tables] 🎯 NEXT: This DataFrame will be chunked and appear in Knowledge Base")
            print(f"[process_pdf_tables] {'-'*70}")
            
            # Create metadata for this table
            table_metadata = {
                'table_index': table_idx,
                'bbox_info': bbox_info,
                'has_image': table_image is not None
            }
            
            # Add page information if available
            if bbox_info and len(bbox_info) > 0:
                page_info = bbox_info[0]  # (page, x_min, x_max, y_min, y_max)
                if len(page_info) >= 5:
                    table_metadata.update({
                        'page': page_info[0],
                        'bbox': [page_info[1], page_info[2], page_info[3], page_info[4]]
                    })
            
            # Create filename for this table
            table_filename = f"{filename}_table_{table_idx}"
            if 'page' in table_metadata:
                table_filename += f"_page_{table_metadata['page']}"
            
            # Process DataFrame using table.py logic
            table_chunks = process_dataframe_with_table_logic(
                df,
                filename=table_filename,
                lang=lang,
                parser_config=parser_config,
                kb_id=kb_id,
                callback=None  # Don't pass callback to avoid nested progress
            )
            
            # Add table-specific metadata to each chunk
            for chunk in table_chunks:
                # Add source metadata
                if 'source_metadata' not in chunk:
                    chunk['source_metadata'] = {}
                chunk['source_metadata'].update(table_metadata)
                
                # Add chunk type and processing method
                chunk['chunk_type'] = 'pdf_table'
                chunk['processing_method'] = 'table_py_advanced_chunking'
                
                # Add spatial positioning if available
                if 'bbox' in table_metadata and table_metadata['bbox']:
                    bbox = table_metadata['bbox']
                    page = table_metadata.get('page', 1)
                    chunk['table_position'] = f"@@{page}\t{bbox[0]:.1f}\t{bbox[1]:.1f}\t{bbox[2]:.1f}\t{bbox[3]:.1f}##"
                
                # Keep original document metadata
                chunk.update({
                    "docnm_kwd": doc.get("docnm_kwd", filename),
                    "title_tks": doc.get("title_tks", [])
                })
            
            all_chunks.extend(table_chunks)
            print(f"[process_pdf_tables] ✅ Table {table_idx + 1} generated {len(table_chunks)} chunks")
            
            # Show detailed chunk information for debugging
            if table_chunks:
                print(f"[process_pdf_tables] 🎯 FINAL CHUNKS - What appears in Knowledge Base UI:")
                print(f"[process_pdf_tables]   📦 Generated {len(table_chunks)} chunks from table {table_idx + 1}")
                for i, chunk in enumerate(table_chunks[:2]):  # Show first 2 chunks in detail
                    print(f"[process_pdf_tables] 📋 Chunk {i+1} full content analysis:")
                    print(f"[process_pdf_tables]   🔑 All keys: {list(chunk.keys())}")
                    
                    # Show text content that will appear in UI
                    if 'content_ltks' in chunk:
                        tokens = chunk['content_ltks']
                        text_content = ' '.join(tokens) if isinstance(tokens, list) else str(tokens)
                        print(f"[process_pdf_tables]   📝 UI Display Text: '{text_content[:300]}{'...' if len(text_content) > 300 else ''}'")
                        print(f"[process_pdf_tables]   📊 Token count: {len(tokens) if isinstance(tokens, list) else 'N/A'}")
                    
                    # Show metadata fields
                    for key, value in chunk.items():
                        if key.endswith('_kwd') or key.endswith('_tks') or key.endswith('_long') or key.endswith('_flt'):
                            print(f"[process_pdf_tables]   📊 {key}: {value}")
                    
                    if 'source_metadata' in chunk:
                        print(f"[process_pdf_tables]   📍 Source info: {chunk['source_metadata']}")
                    print(f"[process_pdf_tables]   {'-'*50}")
                
                if len(table_chunks) > 2:
                    print(f"[process_pdf_tables]   ... and {len(table_chunks) - 2} more chunks")
                print(f"[process_pdf_tables] {'-'*70}")
            
        except Exception as e:
            print(f"[process_pdf_tables] Error processing table {table_idx + 1}: {str(e)}")
            continue
        
        # Update progress
        if callback:
            progress = (table_idx + 1) / len(tables)
            callback(prog=progress, msg=f"Processed table {table_idx + 1}")
    
    print(f"[process_pdf_tables] Total chunks generated from all tables: {len(all_chunks)}")
    return all_chunks


def parse_html_table_to_dataframe(html_table):
    """
    Parse HTML table string to pandas DataFrame.
    
    Args:
        html_table: HTML table string
        
    Returns:
        pandas DataFrame or None if parsing fails
    """
    print(f"[parse_html_table] 🔄 Starting HTML table parsing...")
    print(f"[parse_html_table] 📄 HTML content length: {len(html_table)} characters")
    print(f"[parse_html_table] 🏷️ HTML preview (first 300 chars): {html_table[:300]}...")
    print(f"[parse_html_table] 🎯 SOURCE TRACING - This HTML came from PDF OCR processing")
    print(f"[parse_html_table] 📝 Raw HTML structure analysis:")
    print(f"[parse_html_table]   • Contains <table>: {'<table' in html_table.lower()}")
    print(f"[parse_html_table]   • Contains <tr>: {'<tr' in html_table.lower()}")
    print(f"[parse_html_table]   • Contains <td>: {'<td' in html_table.lower()}")
    print(f"[parse_html_table]   • Contains <th>: {'<th' in html_table.lower()}")
    
    # Count table elements for debugging
    import re
    tr_count = len(re.findall(r'<tr[^>]*>', html_table, re.IGNORECASE))
    td_count = len(re.findall(r'<td[^>]*>', html_table, re.IGNORECASE))
    th_count = len(re.findall(r'<th[^>]*>', html_table, re.IGNORECASE))
    print(f"[parse_html_table]   • Detected: {tr_count} rows, {td_count} data cells, {th_count} header cells")
    print(f"[parse_html_table] {'-'*50}")
    
    try:
        import pandas as pd
        from io import StringIO
        
        # Try using pandas read_html first (most robust)
        try:
            print(f"[parse_html_table] 🔄 Attempting pandas read_html parsing...")
            dfs = pd.read_html(StringIO(html_table))
            if dfs and len(dfs) > 0:
                df = dfs[0]
                print(f"[parse_html_table] ✅ SUCCESS with pd.read_html:")
                print(f"[parse_html_table]   📊 Dimensions: {len(df)} rows × {len(df.columns)} columns")
                print(f"[parse_html_table]   🏷️ Columns: {list(df.columns)}")
                print(f"[parse_html_table]   📝 First row data: {df.iloc[0].tolist() if len(df) > 0 else 'N/A'}")
                print(f"[parse_html_table] 🎯 RESULT: This DataFrame will become Knowledge Base entries")
                return df
        except Exception as e:
            print(f"[parse_html_table] ❌ pd.read_html failed: {str(e)}")
            print(f"[parse_html_table] 🔄 Trying manual parsing with BeautifulSoup...")
        
        # Fallback: Manual HTML parsing using BeautifulSoup
        try:
            if not HAS_BEAUTIFULSOUP:
                raise ImportError("BeautifulSoup not available")
                
            print(f"[parse_html_table] 🔄 Using BeautifulSoup for HTML parsing...")
            soup = BeautifulSoup(html_table, 'html.parser')
            table = soup.find('table')
            
            if not table:
                print("[parse_html_table] ❌ No table tag found in HTML")
                return None
            
            print(f"[parse_html_table] ✅ Found table element, extracting structure...")
            
            # Extract headers
            headers = []
            header_row = table.find('tr')
            if header_row:
                for th in header_row.find_all(['th', 'td']):
                    header_text = th.get_text(strip=True)
                    headers.append(header_text)
                    print(f"[parse_html_table]   📋 Header: '{header_text}'")
            
            print(f"[parse_html_table] 📊 Extracted {len(headers)} headers: {headers}")
            
            # Extract data rows
            rows = []
            all_trs = table.find_all('tr')
            print(f"[parse_html_table] 🔍 Found {len(all_trs)} total rows, processing data rows...")
            
            for i, tr in enumerate(all_trs[1:], 1):  # Skip header row
                row = []
                for td in tr.find_all(['td', 'th']):
                    cell_text = td.get_text(strip=True)
                    row.append(cell_text)
                if row:  # Only add non-empty rows
                    rows.append(row)
                    print(f"[parse_html_table]   📝 Row {i}: {row}")
                    
            print(f"[parse_html_table] 📊 Extracted {len(rows)} data rows")
            
            # Create DataFrame
            if headers and rows:
                print(f"[parse_html_table] 🔧 Creating DataFrame from extracted data...")
                # Ensure all rows have the same length as headers
                max_cols = len(headers)
                normalized_rows = []
                for i, row in enumerate(rows):
                    # Pad or truncate row to match header length
                    if len(row) < max_cols:
                        padded_row = row + [''] * (max_cols - len(row))
                        print(f"[parse_html_table]   ⚠️  Row {i+1} padded from {len(row)} to {len(padded_row)} cells")
                        normalized_rows.append(padded_row)
                    elif len(row) > max_cols:
                        truncated_row = row[:max_cols]
                        print(f"[parse_html_table]   ⚠️  Row {i+1} truncated from {len(row)} to {len(truncated_row)} cells")
                        normalized_rows.append(truncated_row)
                    else:
                        normalized_rows.append(row)
                
                df = pd.DataFrame(normalized_rows, columns=headers)
                print(f"[parse_html_table] ✅ SUCCESS with BeautifulSoup:")
                print(f"[parse_html_table]   📊 Final DataFrame: {len(df)} rows × {len(df.columns)} columns")
                print(f"[parse_html_table]   🏷️ Column names: {list(df.columns)}")
                if len(df) > 0:
                    print(f"[parse_html_table]   📝 Sample data (first row): {df.iloc[0].tolist()}")
                print(f"[parse_html_table] 🎯 RESULT: This DataFrame will become Knowledge Base entries")
                return df
            else:
                print("[parse_html_table] ❌ No valid headers or rows found")
                return None
                
        except ImportError:
            print("[parse_html_table] BeautifulSoup not available, trying basic regex parsing")
        except Exception as e:
            print(f"[parse_html_table] BeautifulSoup parsing failed: {str(e)}")
        
        # Final fallback: Basic regex parsing (less robust)
        import re
        
        # Extract all td/th content
        cell_pattern = r'<(?:td|th)[^>]*>(.*?)</(?:td|th)>'
        cells = re.findall(cell_pattern, html_table, re.DOTALL | re.IGNORECASE)
        
        # Clean up cell content
        cells = [re.sub(r'<[^>]+>', '', cell).strip() for cell in cells]
        
        # Extract row structure
        row_pattern = r'<tr[^>]*>(.*?)</tr>'
        row_matches = re.findall(row_pattern, html_table, re.DOTALL | re.IGNORECASE)
        
        if not row_matches:
            print("[parse_html_table] No table rows found with regex")
            return None
        
        rows_data = []
        for row_html in row_matches:
            row_cells = re.findall(cell_pattern, row_html, re.DOTALL | re.IGNORECASE)
            row_cells = [re.sub(r'<[^>]+>', '', cell).strip() for cell in row_cells]
            if row_cells:
                rows_data.append(row_cells)
        
        if not rows_data:
            print("[parse_html_table] No valid rows found with regex")
            return None
        
        # Use first row as headers, rest as data
        headers = rows_data[0] if rows_data else []
        data_rows = rows_data[1:] if len(rows_data) > 1 else []
        
        if not headers:
            print("[parse_html_table] No headers found")
            return None
        
        # Normalize row lengths
        max_cols = len(headers)
        normalized_rows = []
        for row in data_rows:
            if len(row) < max_cols:
                row.extend([''] * (max_cols - len(row)))
            elif len(row) > max_cols:
                row = row[:max_cols]
            normalized_rows.append(row)
        
        df = pd.DataFrame(normalized_rows, columns=headers)
        print(f"[parse_html_table] Successfully parsed with regex: {len(df)} rows, {len(df.columns)} columns")
        return df
        
    except Exception as e:
        print(f"[parse_html_table] All parsing methods failed: {str(e)}")
        return None



if __name__ == "__main__":
    import sys

    def dummy(prog=None, msg=""):
        pass

    # chunk(sys.argv[1], callback=dummy)
    # Test the chunk_table function
    chunk_table(sys.argv[1], callback=dummy, records_per_chunk=3)
