import json
import os
import re
import base64
from io import BytesIO
from PIL import Image, ImageDraw
import ast
from google.api_core.client_options import ClientOptions
from google.cloud import documentai_v1 as documentai
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from google.cloud import storage

from typing import Optional, Dict, Any

import pdfplumber
from pypdf import PdfReader as pdf2_read
import logging
from timeit import default_timer as timer
import threading
import random

import numpy as np
import pandas as pd
import networkx as nx

import xml.etree.ElementTree as ET
from typing import List, Dict, Any, Optional, Tuple
from statistics import mean
import io

from azure.core.credentials import AzureKeyCredential
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeResult, AnalyzeDocumentRequest

from pathlib import Path
import sys
sys.path.append(str(Path(__file__).resolve().parent.parent.parent))

from api.utils.azure_doc_ai import DocumentGraph, analyze_pickle_file_path, image_to_base64


LOCK_KEY_pdfplumber = "global_shared_lock_pdfplumber"
if LOCK_KEY_pdfplumber not in sys.modules:
    sys.modules[LOCK_KEY_pdfplumber] = threading.Lock()
    
class BaseOCR:
    def __init__(self, model_factory, filename, 
                 key=None, model_id=None, base_url=None, 
                 project_id=None, procesor_id=None, location=None):
        self.model_factory = model_factory
        self.filename = filename
        self.key = key
        self.model_id = model_id
        self.base_url = base_url
        self.project_id = project_id
        self.procesor_id = procesor_id
        self.location = location
        self.page_images = []
        if self.model_factory == 'Azure AI Document Intelligence':
            self._ocr = AzureDocumentAI(base_url=self.base_url, key=self.key, model_id=self.model_id)
        else:
            self._ocr = GoogleDocumentAI(processor_id=self.procesor_id, project_id=self.project_id, key=self.key, location=self.location)
    
    def analyze_document(self, file_path: str):
        raise NotImplementedError
    
    def process_analysis_result(self, result, clean_filename, page):
        raise NotImplementedError
    
    def describe(self, image):
        raise NotImplementedError
    
    def remove_tag(self, txt):
        return re.sub(r"@@[\t0-9.-]+?##", "", txt)
    
    def crop(self, text, ZM=1, need_position=False):
        imgs = []
        poss = []
        for tag in re.findall(r"@@[0-9-]+\t[0-9.\t]+##", text):
            pn, left, right, top, bottom = tag.strip("#").strip("@").split("\t")
            left, right, top, bottom = float(left), float(right), float(top), float(bottom)
            poss.append(([int(p) - 1 for p in pn.split("-")], left, right, top, bottom))
        
        if not poss:
            if need_position:
                return None, None
            return

        max_width = max(np.max([right - left for (_, left, right, _, _) in poss]), 6)
        GAP = 0
        pos = poss[0]
        poss.insert(0, ([pos[0][0]], pos[1], pos[2], max(0, pos[3] - 120), max(pos[3] - GAP, 0)))
        pos = poss[-1]
        poss.append(([pos[0][-1]], pos[1], pos[2], 
                    min(self.page_images[pos[0][-1]].size[1] / ZM, pos[4] + GAP),
                    min(self.page_images[pos[0][-1]].size[1] / ZM, pos[4] + 120)))

        positions = []
        for ii, (pns, left, right, top, bottom) in enumerate(poss):
            right = left + max_width
            bottom *= ZM
            for pn in pns[1:]:
                bottom += self.page_images[pn - 1].size[1]
            
            # Chuẩn hóa tọa độ crop cho trang đầu tiên
            crop_top = top * ZM
            crop_bottom = min(bottom, self.page_images[pns[0]].size[1])
            if crop_bottom <= crop_top:
                continue
            
            # Crop trang đầu tiên
            imgs.append(
                self.page_images[pns[0]].crop((left * ZM, crop_top, right * ZM, crop_bottom))
            )
            if 0 < ii < len(poss) - 1:
                positions.append((pns[0] + self.page_from, left, right, top, crop_bottom / ZM))
            
            bottom -= self.page_images[pns[0]].size[1]
            for pn in pns[1:]:
                # Chuẩn hóa tọa độ crop cho các trang tiếp theo
                crop_bottom = min(bottom, self.page_images[pn].size[1])
                if crop_bottom <= 0:
                    continue
                # Crop các trang tiếp theo
                imgs.append(
                    self.page_images[pn].crop((left * ZM, 0, right * ZM, crop_bottom))
                )
                if 0 < ii < len(poss) - 1:
                    positions.append((pn + self.page_from, left, right, 0, crop_bottom / ZM))
                bottom -= self.page_images[pn].size[1]

        if not imgs:
            if need_position:
                return None, None
            return
        
        height = 0
        for img in imgs:
            height += img.size[1] + GAP
        height = int(height)
        width = int(np.max([i.size[0] for i in imgs]))
        pic = Image.new("RGB", (width, height), (245, 245, 245))
        height = 0
        for ii, img in enumerate(imgs):
            if ii == 0 or ii + 1 == len(imgs):
                img = img.convert('RGBA')
                overlay = Image.new('RGBA', img.size, (0, 0, 0, 0))
                overlay.putalpha(128)
                img = Image.alpha_composite(img, overlay).convert("RGB")
            pic.paste(img, (0, int(height)))
            height += img.size[1] + GAP

        # Thu nhỏ ảnh tổng hợp về tỷ lệ gốc
        pic = pic.resize((int(pic.width / ZM), int(pic.height / ZM)), Image.LANCZOS)

        if need_position:
            return pic, positions
        return pic


    def __images__(self, fnm, zoomin=1, page_from=0,
                   page_to=299, callback=None, **kwargs):
        from api.db.services.task_service import TaskService
        def cancel_if_requested():
            doc_id = kwargs.get("doc_id")
            if doc_id and TaskService.do_cancel_by_docid(doc_id):
                if callback:
                    callback(-1, "Process __images__ canceled by user.")
                print("Process __images__ Canceled by user.")
                raise Exception("Process __images__ canceled by user.")
        self.boxes = []
        self.mean_height = []
        self.mean_width = []
        self.page_cum_height = [0]
        self.page_from = page_from
        start = timer()
        print('Dô BaseOCR __image__ xử lý rồi nè!!!')
        try:
            with sys.modules[LOCK_KEY_pdfplumber]:
                self.pdf = pdfplumber.open(fnm) if isinstance(
                    fnm, str) else pdfplumber.open(BytesIO(fnm))
                self.page_images = [p.to_image(resolution=72 * zoomin).annotated for i, p in
                                    enumerate(self.pdf.pages[page_from:page_to])]
                try:
                    self.page_chars = [[c for c in page.dedupe_chars().chars if self._has_color(c)] for page in self.pdf.pages[page_from:page_to]]
                except Exception as e:
                    logging.warning(f"Failed to extract characters for pages {page_from}-{page_to}: {str(e)}")
                    self.page_chars = [[] for _ in range(page_to - page_from)]  # If failed to extract, using empty list instead.
                    
                self.total_page = len(self.pdf.pages)
        except Exception:
            logging.exception("Document AI __images__")
        logging.info(f"__images__ dedupe_chars cost {timer() - start}s")

        self.outlines = []
        try:
            self.pdf = pdf2_read(fnm if isinstance(fnm, str) else BytesIO(fnm))
            outlines = self.pdf.outline

            def dfs(arr, depth):
                for a in arr:
                    if isinstance(a, dict):
                        self.outlines.append((a["/Title"], depth))
                        continue
                    dfs(a, depth + 1)

            dfs(outlines, 0)
        except Exception as e:
            logging.warning(f"Outlines exception: {e}")
        finally:
            self.pdf.close()
        if not self.outlines:
            logging.warning("Miss outlines")
        

        logging.debug("Images converted.")
        self.is_english = [re.search(r"[a-zA-Z0-9,/¸;:'\[\]\(\)!@#$%^&*\"?<>._-]{30,}", "".join(
            random.choices([c["text"] for c in self.page_chars[i]], k=min(100, len(self.page_chars[i]))))) for i in
                           range(len(self.page_chars))]
        if sum([1 if e else 0 for e in self.is_english]) > len(
                self.page_images) / 2:
            self.is_english = True
        else:
            self.is_english = False

        start = timer()
        for i, img in enumerate(self.page_images):
            cancel_if_requested()
            chars = self.page_chars[i] if not self.is_english else []
            self.mean_height.append(
                np.median(sorted([c["height"] for c in chars])) if chars else 0
            )
            self.mean_width.append(
                np.median(sorted([c["width"] for c in chars])) if chars else 8
            )
            self.page_cum_height.append(img.size[1] / zoomin)
            j = 0
            while j + 1 < len(chars):
                if chars[j]["text"] and chars[j + 1]["text"] \
                        and re.match(r"[0-9a-zA-Z,.:;!%]+", chars[j]["text"] + chars[j + 1]["text"]) \
                        and chars[j + 1]["x0"] - chars[j]["x1"] >= min(chars[j + 1]["width"],
                                                                       chars[j]["width"]) / 2:
                    chars[j]["text"] += " "
                j += 1
            # if callback and i % 6 == 5:
            #     callback(prog=(i + 1) * 0.6 / len(self.page_images), msg="")
            if callback:
                print(f"DEBUGGING ======:\nPage {i + 1} processed, total pages: {len(self.page_images)}")
                callback(prog=0.2+ 0.1*(i + 1)/ len(self.page_images), msg="")
        logging.info(f"__images__ {len(self.page_images)} pages cost {timer() - start}s")
        
        if not self.is_english and not any(
                [c for c in self.page_chars]) and self.boxes:
            bxes = [b for bxs in self.boxes for b in bxs]
            self.is_english = re.search(r"[\na-zA-Z0-9,/¸;:'\[\]\(\)!@#$%^&*\"?<>._-]{30,}",
                                        "".join([b["text"] for b in random.choices(bxes, k=min(30, len(bxes)))]))

        logging.debug("Is it English:", self.is_english)

        self.page_cum_height = np.cumsum(self.page_cum_height)
        assert len(self.page_cum_height) == len(self.page_images) + 1
        if len(self.boxes) == 0 and zoomin < 9:
            self.__images__(fnm, zoomin * 3, page_from, page_to, callback)
            
    def _has_color(self, o):
        if o.get("ncs", "") == "DeviceGray":
            if o["stroking_color"] and o["stroking_color"][0] == 1 and o["non_stroking_color"] and \
                    o["non_stroking_color"][0] == 1:
                if re.match(r"[a-zT_\[\]\(\)-]+", o.get("text", "")):
                    return False
        return True


class GoogleDocumentAI():
    def __init__(self, project_id: str, location: str, processor_id: str, key):
        """
        Initialize the Google Document AI OCR processor.
        
        Args:
            project_id: Google Cloud project ID
            location: Google Cloud location (e.g., "us")
            processor_id: Document AI processor ID
            key: Load from file json to Google Cloud credentials file (optional)
        """
        # Initialize Document AI client
        self.project_id = project_id
        self.location = location
        self.processor_id = processor_id
        
        # Set credentials if provided
        credentials = None
        if key:
            try:
                credentials_info = json.loads(key) if isinstance(key, str) else key
                if not isinstance(credentials_info, dict):
                    raise ValueError("Credentials key must be a valid JSON object")
                
                credentials = Credentials.from_authorized_user_info(
                    info=credentials_info,
                    scopes=["https://www.googleapis.com/auth/cloud-platform"]
                )
            except json.JSONDecodeError:
                raise ValueError("Invalid JSON format for credentials key")
            except Exception as e:
                raise ValueError(f"Failed to load credentials: {str(e)}")
        
        # Initialize Document AI client
        self._init_document_ai(credentials)
    
    def _init_document_ai(self, credentials: Optional[Credentials] = None):
        """Initialize Document AI client and processor."""
        try:
            opts = ClientOptions(api_endpoint=f"{self.location}-documentai.googleapis.com")
            self.client = documentai.DocumentProcessorServiceClient(
                client_options=opts,
                credentials=credentials  # Truyền credentials nếu có
            )
            self.processor_name = self.client.processor_path(self.project_id, self.location, self.processor_id)
            
            # Default to processing the first page only
            individual_page_selector = documentai.ProcessOptions.IndividualPageSelector(pages=[1])
            self.process_options = documentai.ProcessOptions(individual_page_selector=individual_page_selector)
        except Exception as e:
            raise RuntimeError(f"Failed to initialize Document AI client: {str(e)}")
        
    def describe(self, image_content, mime_type: str='image/jpeg', field_mask: Optional[str] = None):
        # Load binary data
        raw_document = documentai.RawDocument(content=image_content, mime_type=mime_type)
        # Configure the process request
        request = documentai.ProcessRequest(
            name=self.processor_name,
            raw_document=raw_document,
            field_mask=field_mask,
            process_options=self.process_options,
        )
        result = self.client.process_document(request=request)
        document = result.document
        return document, 0
    
    def document_to_content(self, image):
        doc, _ = self.describe(image_to_bytes(image))
        doc_dict2 = documentai.Document.to_dict(doc)
        doc_json = json.loads(json.dumps(doc_dict2, ensure_ascii=False))
        return doc_json.get("text","")

    def analyze_document(self, images, mime_type: str='image/jpeg', field_mask: Optional[str] = None, callback=None, **kwargs):
        from api.db.services.task_service import TaskService
        def cancel_if_requested():
            doc_id = kwargs.get("doc_id")
            if doc_id and TaskService.do_cancel_by_docid(doc_id):
                if callback:
                    callback(-1, "Pdf __Call__  canceled by user.")
                print("Pdf __Call__ by user.")
                raise Exception("Pdf __Call__  canceled by user.")
        
        
        sections_all = []
        tables_all = []
        for idx, image in enumerate(images):
            cancel_if_requested()
            doc, _ = self.describe(image_to_bytes(image))
            doc_dict2 = documentai.Document.to_dict(doc)
            doc_json = json.loads(json.dumps(doc_dict2, ensure_ascii=False))
            extracted_info = self.extract_document_info(doc_json, idx)
        
            sections, tables = self.extract_sections_and_tables(extracted_info)
            sections_all += sections
            tables_all += tables
            if callback:
                callback(prog=0.3+ 0.1*(idx + 1)/ len(images), msg="")
        return sections_all, tables_all
        
    def extract_document_info(self, json_data: Dict[str, Any], index) -> Dict[str, Any]:
        """
        Extract information from Google Document AI JSON Result file.
        Arguments:
        json_data: Dict containing JSON data from Google Document AI.

        Returns:
        Dict containing extracted information: text, pages (with page_number, bbox),
        tables and images.
        """
        result = {
            "text": "",
            "pages": [],
            "tables": [],
            "images": []
        }
        
        try:
            result["text"] = json_data.get("text", "")
            
            for page in json_data.get("pages", []):
                page_info = {
                    "page_number": int(page.get("page_number", 0))+index,
                    "bboxes": [],
                    "dimension": page.get("dimension", {})
                }
                
                for block in page.get("blocks", []):
                    bbox = block.get("layout", {}).get("bounding_poly", {})
                    page_info["bboxes"].append({
                        "type": "block",
                        "vertices": bbox.get("vertices", []),
                        "normalized_vertices": bbox.get("normalized_vertices", []),
                        "confidence": block.get("confidence", 0.0),
                        "text_segment": block.get("layout", {}).get("text_anchor", {}).get("text_segments", [])
                    })
                
                for paragraph in page.get("paragraphs", []):
                    bbox = paragraph.get("layout", {}).get("bounding_poly", {})
                    page_info["bboxes"].append({
                        "type": "paragraph",
                        "vertices": bbox.get("vertices", []),
                        "normalized_vertices": bbox.get("normalized_vertices", []),
                        "confidence": paragraph.get("confidence", 0.0),
                        "text_segment": paragraph.get("layout", {}).get("text_anchor", {}).get("text_segments", [])
                    })
                
                for line in page.get("lines", []):
                    bbox = line.get("layout", {}).get("bounding_poly", {})
                    page_info["bboxes"].append({
                        "type": "line",
                        "vertices": bbox.get("vertices", []),
                        "normalized_vertices": bbox.get("normalized_vertices", []),
                        "confidence": line.get("confidence", 0.0),
                        "text_segment": line.get("layout", {}).get("text_anchor", {}).get("text_segments", [])
                    })
                
                result["pages"].append(page_info)
            
            tables_found = False
            for page in json_data.get("pages", []):
                tables = page.get("tables", [])
                if tables:
                    tables_found = True
                    for table in tables:
                        table_bbox = self.calculate_table_bbox_from_cells(table, padding=10)
                        json_bbox = table.get("bbox", {})
                        
                        table_info = {
                            "page_number": int(page.get("page_number", 0))+index,
                            "json_bbox": {
                                "vertices": json_bbox.get("vertices", []),
                                "normalized_vertices": json_bbox.get("normalized_vertices", [])
                            },
                            "calculated_bbox": table_bbox,
                            "header_rows": [
                                {
                                    "cells": [
                                        {
                                            "bbox": cell.get("layout", {}).get("bounding_poly", {}),
                                            "text_segment": cell.get("layout", {}).get("text_anchor", {}).get("text_segments", []),
                                            "confidence": cell.get("layout", {}).get("confidence", 0.0)
                                        } for cell in row.get("cells", [])
                                    ]
                                } for row in table.get("header_rows", [])
                            ],
                            "body_rows": [
                                {
                                    "cells": [
                                        {
                                            "bbox": cell.get("layout", {}).get("bounding_poly", {}),
                                            "text_segment": cell.get("layout", {}).get("text_anchor", {}).get("text_segments", []),
                                            "confidence": cell.get("layout", {}).get("confidence", 0.0)
                                        } for cell in row.get("cells", [])
                                    ]
                                } for row in table.get("body_rows", [])
                            ],
                            "confidence": table.get("confidence", 0.0)
                        }
                        result["tables"].append(table_info)
            
            if not tables_found:
                print("Warning: No tables found in the JSON data. Ensure the Document AI processor is configured to detect tables.")
            
            for page in json_data.get("pages", []):
                image = page.get("image", {})
                if image:
                    result["images"].append({
                        "page_number": int(page.get("page_number", 0))+index,
                        "content": image.get("content", ""),
                        "mime_type": image.get("mime_type", ""),
                        "width": image.get("width", 0),
                        "height": image.get("height", 0)
                    })
        
        except Exception as e:
            raise RuntimeError(f"Failed to extract document info: {str(e)}")
        
        return result

    def calculate_table_bbox_from_cells(self, table: Dict[str, Any], padding: int = 10) -> Dict[str, Any]:
        """
        Compute the bounding bbox from all points of the cells in the table, adding padding to expand it.
        Args:
        table: Dict containing the table information.
        padding: The padding (pixels) to expand the bbox.

        Returns:
        Dict containing the vertices and normalized_vertices of the bbox.
        """
        all_vertices = []
        all_normalized_vertices = []
        
        for row in table.get("header_rows", []) + table.get("body_rows", []):
            for cell in row.get("cells", []):
                bbox = cell.get("layout", {}).get("bounding_poly", {})
                vertices = bbox.get("vertices", [])
                normalized_vertices = bbox.get("normalized_vertices", [])
                
                if vertices:
                    all_vertices.extend(vertices)
                if normalized_vertices:
                    all_normalized_vertices.extend(normalized_vertices)
                
                # print(f"Cell bbox vertices: {vertices}")
        
        if not all_vertices:
            return {"vertices": [], "normalized_vertices": []}
        
        x_min = min(v["x"] for v in all_vertices)
        x_max = max(v["x"] for v in all_vertices)
        y_min = min(v["y"] for v in all_vertices)
        y_max = max(v["y"] for v in all_vertices)
        
        norm_x_min = min(v["x"] for v in all_normalized_vertices)
        norm_x_max = max(v["x"] for v in all_normalized_vertices)
        norm_y_min = min(v["y"] for v in all_normalized_vertices)
        norm_y_max = max(v["y"] for v in all_normalized_vertices)
        
        x_min -= padding
        x_max += padding
        y_min -= padding
        y_max += padding
        
        # print(f"Table bbox extremes: x_min={x_min}, x_max={x_max}, y_min={y_min}, y_max={y_max}")
        
        return {
            "vertices": [
                {"x": x_min, "y": y_min},
                {"x": x_max, "y": y_min},
                {"x": x_max, "y": y_max},
                {"x": x_min, "y": y_max}
            ],
            "normalized_vertices": [
                {"x": norm_x_min - (padding / 3508), "y": norm_y_min - (padding / 2481)},
                {"x": norm_x_max + (padding / 3508), "y": norm_y_min - (padding / 2481)},
                {"x": norm_x_max + (padding / 3508), "y": norm_y_max + (padding / 2481)},
                {"x": norm_x_min - (padding / 3508), "y": norm_y_max + (padding / 2481)}
            ]
        }

    def extract_sections_and_tables(self, extracted_info):
        """
        Extract a list of sections and tables from extracted_info.
        Args:
        extracted_info: Dict containing information from extract_document_info.
        json_data: Dict containing the original JSON data to extract the text.

        Returns:
        Tuple containing:

        - sections: List of tuples (text, bbox_string) with the format (text, '@@page_number\tbbox1\tbbox2\tbbox3\tbbox4##')

        - tables: List of tuples ((image, captions), [(page_number, x_min, x_max, y_min, y_max)])
        """
        sections = []
        tables = []
        full_text = extracted_info.get("text", "")
        
        try:
            # Lấy danh sách sections
            for page in extracted_info.get("pages", []):
                page_number = page.get("page_number", 0)
                
                # Lấy danh sách bbox của các bảng trên trang này
                table_bboxes = []
                for table in extracted_info.get("tables", []):
                    if table.get("page_number", 0) == page_number:
                        calc_bbox = table.get("calculated_bbox", {})
                        vertices = calc_bbox.get("vertices", [])
                        if len(vertices) >= 4:
                            x_min = min(v["x"] for v in vertices)
                            x_max = max(v["x"] for v in vertices)
                            y_min = min(v["y"] for v in vertices)
                            y_max = max(v["y"] for v in vertices)
                            table_bboxes.append((x_min, x_max, y_min, y_max))
                
                # Lấy các sections không nằm trong bảng
                for bbox in page.get("bboxes", []):
                    vertices = bbox.get("vertices", [])
                    if len(vertices) < 4:
                        continue
                    
                    # Tính tọa độ bbox
                    x_min = min(v["x"] for v in vertices)
                    x_max = max(v["x"] for v in vertices)
                    y_min = min(v["y"] for v in vertices)
                    y_max = max(v["y"] for v in vertices)
                    
                    # Kiểm tra xem bbox có nằm trong khu vực bảng không
                    is_in_table = False
                    for table_x_min, table_x_max, table_y_min, table_y_max in table_bboxes:
                        # Nếu bbox nằm hoàn toàn trong khu vực bảng, bỏ qua
                        if (x_min >= table_x_min and x_max <= table_x_max and
                            y_min >= table_y_min and y_max <= table_y_max):
                            is_in_table = True
                            break
                    
                    if not is_in_table:
                        # Lấy văn bản từ text_segment
                        text_segments = bbox.get("text_segment", [])
                        if text_segments:
                            start_index = min(int(seg.get("start_index", 0)) for seg in text_segments)
                            end_index = max(int(seg.get("end_index", 0)) for seg in text_segments)
                            text = full_text[start_index:end_index].strip()
                            if text:
                                bbox_string = f"@@{page_number}\t{x_min}\t{x_max}\t{y_min}\t{y_max}##"
                                sections.append((text, bbox_string))
            
            # Lấy danh sách tables
            for image_info in extracted_info.get("images", []):
                page_number = image_info.get("page_number", 0)
                base64_content = image_info.get("content", "")
                if not base64_content:
                    continue
                
                # Giải mã base64 thành hình ảnh
                image_data = base64.b64decode(base64_content)
                full_image = Image.open(io.BytesIO(image_data)).convert("RGB")
                
                # Điều chỉnh tỷ lệ tọa độ
                json_width, json_height = 3508, 2481
                img_width, img_height = full_image.size
                x_scale = img_width / json_width
                y_scale = img_height / json_height
                
                for table in extracted_info.get("tables", []):
                    if table.get("page_number", 0) == page_number:
                        calc_bbox = table.get("calculated_bbox", {})
                        vertices = calc_bbox.get("vertices", [])
                        if len(vertices) < 4:
                            continue
                        
                        # Tính tọa độ bbox
                        x_min = min(v["x"] for v in vertices) * x_scale
                        x_max = max(v["x"] for v in vertices) * x_scale
                        y_min = min(v["y"] for v in vertices) * y_scale
                        y_max = max(v["y"] for v in vertices) * y_scale
                        
                        # Cắt hình ảnh bảng
                        table_image = full_image.crop((x_min, y_min, x_max, y_max))
                        
                        # Tìm các đoạn văn bản không thuộc bảng nhưng nằm trong khu vực bbox (captions)
                        captions = []
                        for page in extracted_info.get("pages", []):
                            if page.get("page_number", 0) == page_number:
                                for bbox in page.get("bboxes", []):
                                    bbox_vertices = bbox.get("vertices", [])
                                    if len(bbox_vertices) < 4:
                                        continue
                                    bx_min = min(v["x"] for v in bbox_vertices) * x_scale
                                    bx_max = max(v["x"] for v in bbox_vertices) * x_scale
                                    by_min = min(v["y"] for v in bbox_vertices) * y_scale
                                    by_max = max(v["y"] for v in bbox_vertices) * y_scale
                                    # Kiểm tra nếu bbox nằm trong khu vực bảng nhưng không hoàn toàn trùng với ô
                                    if (bx_min >= x_min and bx_max <= x_max and by_min >= y_min and by_max <= y_max):
                                        # Kiểm tra xem bbox có trùng với ô nào không
                                        is_cell = False
                                        for row in table.get("header_rows", []) + table.get("body_rows", []):
                                            for cell in row.get("cells", []):
                                                cell_bbox = cell.get("bbox", {})
                                                cell_vertices = cell_bbox.get("vertices", [])
                                                if len(cell_vertices) < 4:
                                                    continue
                                                cx_min = min(v["x"] for v in cell_vertices) * x_scale
                                                cx_max = max(v["x"] for v in cell_vertices) * x_scale
                                                cy_min = min(v["y"] for v in cell_vertices) * y_scale
                                                cy_max = max(v["y"] for v in cell_vertices) * y_scale
                                                if (abs(bx_min - cx_min) < 1 and abs(bx_max - cx_max) < 1 and
                                                    abs(by_min - cy_min) < 1 and abs(by_max - cy_max) < 1):
                                                    is_cell = True
                                                    break
                                            if is_cell:
                                                break
                                        if not is_cell:
                                            text_segments = bbox.get("text_segment", [])
                                            if text_segments:
                                                start_index = min(int(seg.get("start_index", 0)) for seg in text_segments)
                                                end_index = max(int(seg.get("end_index", 0)) for seg in text_segments)
                                                text = full_text[start_index:end_index].strip()
                                                if text:
                                                    captions.append(text)
                        
                        # Tạo HTML cho bảng
                        html = "<table>"
                        if captions:
                            html += f"<caption>{captions[0]}</caption>\n"
                        html += "<tr>"
                        for row in table.get("header_rows", []):
                            for cell in row.get("cells", []):
                                text_segments = cell.get("text_segment", [])
                                if text_segments:
                                    start_index = min(int(seg.get("start_index", 0)) for seg in text_segments)
                                    end_index = max(int(seg.get("end_index", 0)) for seg in text_segments)
                                    cell_text = full_text[start_index:end_index].strip()
                                    html += f"<td>{cell_text}</td>"
                        html += "</tr>\n"
                        for row in table.get("body_rows", []):
                            html += "<tr>"
                            for cell in row.get("cells", []):
                                text_segments = cell.get("text_segment", [])
                                if text_segments:
                                    start_index = min(int(seg.get("start_index", 0)) for seg in text_segments)
                                    end_index = max(int(seg.get("end_index", 0)) for seg in text_segments)
                                    cell_text = full_text[start_index:end_index].strip()
                                    html += f"<td>{cell_text}</td>"
                            html += "</tr>\n"
                        html += "</table>"
                        
                        tables.append(((table_image, html), [(page_number, x_min, x_max, y_min, y_max)]))
        
        except Exception as e:
            raise RuntimeError(f"Failed to extract sections and tables: {str(e)}")
        
        return sections, tables




def image_to_bytes(image: Image.Image, format="JPEG") -> bytes:
    """Convert PIL Image to bytes."""
    img_byte_arr = io.BytesIO()
    image.save(img_byte_arr, format=format)
    return img_byte_arr.getvalue()
    
    
    
class AzureDocumentAI():

    def __init__(self, base_url: str, key: str, model_id: str):
        # super().__init__()
        self.client = DocumentIntelligenceClient(endpoint=base_url, credential=AzureKeyCredential(key))
        self.model_id = model_id
        self.original_image = []
        # self.page_images = []
        
    def describe(self, image):
        poller = self.client.begin_analyze_document(
            self.model_id,
            AnalyzeDocumentRequest(bytes_source=image),
        )

        result: AnalyzeResult = poller.result()
        return result, 0

    def analyze_document(self, image, file_path: str, organize_result=True, page=1):

        clean_filename, pdf_name, _ = analyze_pickle_file_path(file_path)
        print(f"Processing {pdf_name} page {page} with Azure Document AI...")

        poller = self.client.begin_analyze_document(
            self.model_id,
            AnalyzeDocumentRequest(bytes_source=image),
        )
        print(f"Waiting for Azure Document AI to finish processing {pdf_name} page {page}...")
        result: AnalyzeResult = poller.result()
        print(f"Azure Document AI finished processing {pdf_name} page {page}. with result: {result}")
        if organize_result:
            formated_result = self.process_analysis_result(result, pdf_name, page)
        else:
            formated_result = result
        return formated_result

    def process_analysis_result(self, result, pdf_name, page):
        result_graph = AzureDocumentAI.to_networkx(result, pdf_name, page)
        # Store the original analyze_result in the graph for later use
        result_graph.analyze_result = result
        return result_graph

    @staticmethod
    def to_networkx(analyze_result, pdf_name, page):
        graph = DocumentGraph()

        element_codes = []
        not_root_element_codes = []
        if analyze_result.sections:
            for section_idx, section in enumerate(analyze_result.sections):
                section_code = f'/sections/{section_idx}'
                element_codes.append(section_code)
                if section.elements:
                    not_root_element_codes += section['elements']

        if analyze_result.figures:
            for figure_idx, figure in enumerate(analyze_result.figures):
                figure_code = f'/figures/{figure_idx}'
                element_codes.append(figure_code)
                if figure.elements:
                    not_root_element_codes += figure['elements']

        if analyze_result.paragraphs:
            for paragraph_idx, paragraph in enumerate(analyze_result.paragraphs):
                paragraph_code = f'/paragraphs/{paragraph_idx}'
                element_codes.append(paragraph_code)

        if analyze_result.tables:
            for table_idx, table in enumerate(analyze_result.tables):
                table_code = f'/tables/{table_idx}'
                element_codes.append(table_code)
                for cell_idx, cell in enumerate(table.cells):
                    if 'elements' in cell:
                        not_root_element_codes += cell['elements']

        root_element = list(set(element_codes) - set(not_root_element_codes))
        
        # Create a list of tuples with (element_path, offset) for sorting
        root_element_with_offset = []
        for element in root_element:
            _, element_type, element_index = element.split('/')
            element_index = int(element_index)
            # Get the bounding region offset for the element
            if element_type == 'paragraphs':
                offset = analyze_result.paragraphs[element_index].spans[0].offset  # y-coordinate
            elif element_type == 'tables':
                offset = analyze_result.tables[element_index].spans[0].offset
            elif element_type == 'figures':
                if analyze_result.figures and element_index < len(analyze_result.figures):
                    offset = analyze_result.figures[element_index].spans[0].offset
                else:
                    continue  # Skip this element if figures don't exist
            elif element_type == 'sections':
                offset = analyze_result.sections[element_index].spans[0].offset
            else:
                raise Exception(f'element_type {element_type} is not supported')
            root_element_with_offset.append((element, offset))
        
        # Sort by offset
        root_element_with_offset.sort(key=lambda x: x[1])
        root_element = [item[0] for item in root_element_with_offset]

        bigbro_node_id = None
        parent_node_id = None
        parent_node_level = 0

        for element_order, element in enumerate(root_element):
            _, element_type, element_index = element.split('/')
            if element_type == 'paragraphs':
                paragraph_element = analyze_result.paragraphs[int(element_index)]
                self_node_id = AzureDocumentAI.add_paragraph_node(graph, analyze_result, pdf_name, page, paragraph_element, int(element_index), element_order, bigbro_node_id, parent_node_id, parent_node_level)
                if self_node_id is not None:
                    bigbro_node_id = self_node_id
            elif element_type == 'tables':
                table_element = analyze_result.tables[int(element_index)]
                self_node_id = AzureDocumentAI.add_table_node(graph, analyze_result, pdf_name, page, table_element, int(element_index), element_order, bigbro_node_id, parent_node_id, parent_node_level)
                if self_node_id is not None:
                    bigbro_node_id = self_node_id
            elif element_type == 'figures':
                if analyze_result.figures and int(element_index) < len(analyze_result.figures):
                    figure_element = analyze_result.figures[int(element_index)]
                    self_node_id = AzureDocumentAI.add_figure_node(graph, analyze_result, pdf_name, page, figure_element, int(element_index), element_order, bigbro_node_id, parent_node_id, parent_node_level)
                    if self_node_id is not None:
                        bigbro_node_id = self_node_id
            elif element_type == 'sections':
                section_element = analyze_result.sections[int(element_index)]
                self_node_id = AzureDocumentAI.add_section_node(graph, analyze_result, pdf_name, page, section_element, int(element_index), element_order, bigbro_node_id, parent_node_id, parent_node_level)
                if self_node_id is not None:
                    bigbro_node_id = self_node_id
            else:
                raise Exception(f'element_type {element_type} is not supported')

        return graph

    @staticmethod
    def add_section_node(graph: DocumentGraph, analyze_result, pdf_name, page, section, section_idx, element_order, bigbro_node_id, parent_node_id, parent_node_level):
        node_id = DocumentGraph.generate_node_id(pdf_name, page, 'section', section_idx)
        node_level = f"{parent_node_level}.{element_order}"
        if graph.has_node(node_id):
            return None
        content_offset = section['spans'][0].offset
        content_length = section['spans'][0].length
        attrs = {'filename':pdf_name, 'page': page, 'element_index': section_idx, 'content_offset':content_offset, 'content_length':content_length}
        graph.add_node_with_attrs(node_id, node_type='section', node_level=node_level, attrs=attrs)
        if bigbro_node_id is not None:
            graph.add_edge_with_type(bigbro_node_id, node_id, {'relation': 'older_younger'})
            graph.add_edge_with_type(node_id, bigbro_node_id, {'relation': 'younger_older'})
        if parent_node_id is not None:
            graph.add_edge_with_type(parent_node_id, node_id, {'relation': 'parent_child'})
            graph.add_edge_with_type(node_id, parent_node_id, {'relation': 'child_parent'})
        parent_node_id = node_id
        parent_node_level = node_level
        bigbro_node_id = None
        if 'elements' in section:
            for element_order, element_str in enumerate(section['elements']):
                _, element_type, element_index = element_str.split('/')
                if element_type == 'paragraphs':
                    paragraph_element = analyze_result.paragraphs[int(element_index)]
                    self_node_id = AzureDocumentAI.add_paragraph_node(graph, analyze_result, pdf_name, page, paragraph_element, int(element_index), element_order, bigbro_node_id, parent_node_id, parent_node_level)
                    if self_node_id is not None:
                        bigbro_node_id = self_node_id
                elif element_type == 'tables':
                    table_element = analyze_result.tables[int(element_index)]
                    self_node_id = AzureDocumentAI.add_table_node(graph, analyze_result, pdf_name, page, table_element, int(element_index), element_order, bigbro_node_id, parent_node_id, parent_node_level)
                    if self_node_id is not None:
                        bigbro_node_id = self_node_id
                elif element_type == 'figures':
                    if analyze_result.figures and int(element_index) < len(analyze_result.figures):
                        figure_element = analyze_result.figures[int(element_index)]
                        self_node_id = AzureDocumentAI.add_figure_node(graph, analyze_result, pdf_name, page, figure_element, int(element_index), element_order, bigbro_node_id, parent_node_id, parent_node_level)
                        if self_node_id is not None:
                            bigbro_node_id = self_node_id
                elif element_type == 'sections':
                    section_element = analyze_result.sections[int(element_index)]
                    self_node_id = AzureDocumentAI.add_section_node(graph, analyze_result, pdf_name, page, section_element, int(element_index), element_order, bigbro_node_id, parent_node_id, parent_node_level)
                    if self_node_id is not None:
                        bigbro_node_id = self_node_id
                else:
                    raise Exception(f'element_type {element_type} is not supported')
        return node_id
    
    @staticmethod
    def add_paragraph_node(graph: DocumentGraph, analyze_result, pdf_name, page, paragraph, paragraph_idx, element_order, bigbro_node_id, parent_node_id, parent_node_level):
        node_id = DocumentGraph.generate_node_id(pdf_name, page, 'paragraph', paragraph_idx)
        node_level = f"{parent_node_level}.{element_order}"
        if graph.has_node(node_id):
            return None
        assert len(paragraph['boundingRegions']) == 1, 'paragraph boundingRegions size is not 1'
        polygon = paragraph['boundingRegions'][0]['polygon']
        bbox = [polygon[0], polygon[1], polygon[4], polygon[5]]
        content_offset = paragraph['spans'][0]['offset']
        content_length = paragraph['spans'][0]['length']
        attrs = {'filename':pdf_name, 'page': page, 'element_index': paragraph_idx, 'bbox': bbox, 'content': paragraph['content'], 'content_offset': content_offset, 'content_length': content_length}
        graph.add_node_with_attrs(node_id, node_type='paragraph', node_level=node_level, attrs=attrs)
        if bigbro_node_id is not None:
            graph.add_edge_with_type(bigbro_node_id, node_id, {'relation': 'younger'})
            graph.add_edge_with_type(node_id, bigbro_node_id, {'relation': 'older'})
        if parent_node_id is not None:
            graph.add_edge_with_type(parent_node_id, node_id, {'relation': 'child'})
            graph.add_edge_with_type(node_id, parent_node_id, {'relation': 'parent'})
        return node_id
    
    @staticmethod
    def add_table_node(graph: DocumentGraph, analyze_result, pdf_name, page, table, table_idx, element_order, bigbro_node_id, parent_node_id, parent_node_level):
        node_id = DocumentGraph.generate_node_id(pdf_name, page, 'table', table_idx)
        node_level = f"{parent_node_level}.{element_order}"
        if graph.has_node(node_id):
            return None
        
        assert len(table['boundingRegions']) == 1, 'table boundingRegions size is not 1'
        polygon = table.bounding_regions[0].polygon
        bbox = [polygon[0], polygon[1], polygon[4], polygon[5]]
        row_count = table['rowCount']
        column_count = table['columnCount']
        table_content = np.empty((row_count, column_count), dtype='<U10')
        cell_parent_node_id = node_id
        cell_bigbro_node_id = None
        cell_parent_node_level = node_level
        for cell_idx, cell in enumerate(table.cells):
            table_content[cell.row_index][cell.column_index] = cell.content
            element_order = cell.row_index * column_count + cell.column_index
            cell_self_node_id = AzureDocumentAI.add_cell_node(graph, analyze_result, pdf_name, page, table_idx, cell, cell_idx, element_order, cell_bigbro_node_id, cell_parent_node_id, cell_parent_node_level)
            if cell_self_node_id is not None:
                cell_bigbro_node_id = cell_self_node_id
        table_content_df = pd.DataFrame(table_content)
        content_offset = table['spans'][0]['offset']
        content_length = table['spans'][0]['length']
        attrs = {'filename':pdf_name,'page': page, 'element_index': table_idx,
                 'content': table_content_df.to_markdown(), 'bbox': bbox,
                 'row_count':row_count, 'column_count':column_count,
                 'content_offset': content_offset, 'content_length': content_length}
        graph.add_node_with_attrs(node_id, node_type='table', node_level=node_level, attrs=attrs)
        if bigbro_node_id is not None:
            graph.add_edge_with_type(bigbro_node_id, node_id, {'relation': 'younger'})
            graph.add_edge_with_type(node_id, bigbro_node_id, {'relation': 'older'})
        if parent_node_id is not None:
            graph.add_edge_with_type(parent_node_id, node_id, {'relation': 'child'})
            graph.add_edge_with_type(node_id, parent_node_id, {'relation': 'parent'})
        return node_id
    
    @staticmethod
    def add_figure_node(graph: DocumentGraph, analyze_result, pdf_name, page, figure, figure_idx, element_order, bigbro_node_id, parent_node_id, parent_node_level):
        node_id = DocumentGraph.generate_node_id(pdf_name, page, 'figure', figure_idx)
        node_level = f"{parent_node_level}.{element_order}"
        if graph.has_node(node_id):
            return None
        assert len(figure['boundingRegions']) == 1, 'figure boundingRegions size is not 1'
        polygon = figure.bounding_regions[0].polygon
        bbox = [polygon[0], polygon[1], polygon[4], polygon[5]]
        content = figure['caption']['content'] + "\n" if 'caption' in figure else ""
        content_offset = figure['spans'][0]['offset']
        content_length = figure['spans'][0]['length']
        attrs = {'filename': pdf_name, 'page': page, 'element_index': figure_idx, 'bbox': bbox, 'content': content, 'content_offset': content_offset, 'content_length': content_length}
        graph.add_node_with_attrs(node_id, node_type='figure', node_level=node_level, attrs=attrs)
        if bigbro_node_id is not None:
            graph.add_edge_with_type(bigbro_node_id, node_id, {'relation': 'younger'})
            graph.add_edge_with_type(node_id, bigbro_node_id, {'relation': 'older'})
        if parent_node_id is not None:
            graph.add_edge_with_type(parent_node_id, node_id, {'relation': 'child'})
            graph.add_edge_with_type(node_id, parent_node_id, {'relation': 'parent'})

        if 'elements' in figure:
            bigbro_node_id = None
            parent_node_id = node_id
            parent_node_level = node_level
            for element_oder, element_str in enumerate(figure['elements']):
                _, element_type, element_index = element_str.split('/')
                if element_type == 'paragraphs':
                    paragraph_element = analyze_result.paragraphs[int(element_index)]
                    self_node_id = AzureDocumentAI.add_paragraph_node(graph, analyze_result, pdf_name, page, paragraph_element, int(element_index), element_oder, bigbro_node_id, parent_node_id, parent_node_level)
                    if self_node_id is not None:
                        bigbro_node_id = self_node_id
                elif element_type == 'tables':
                    table_element = analyze_result.tables[int(element_index)]
                    self_node_id = AzureDocumentAI.add_table_node(graph, analyze_result, pdf_name, page, table_element, int(element_index), element_oder, bigbro_node_id, parent_node_id, parent_node_level)
                    if self_node_id is not None:
                        bigbro_node_id = self_node_id
                elif element_type == 'figures':
                    if analyze_result.figures and int(element_index) < len(analyze_result.figures):
                        figure_element = analyze_result.figures[int(element_index)]
                        self_node_id = AzureDocumentAI.add_figure_node(graph, analyze_result, pdf_name, page, figure_element, int(element_index), element_oder, bigbro_node_id, parent_node_id, parent_node_level)
                        if self_node_id is not None:
                            bigbro_node_id = self_node_id
                elif element_type == 'sections':
                    section_element = analyze_result.sections[int(element_index)]
                    self_node_id = AzureDocumentAI.add_section_node(graph, analyze_result, pdf_name, page, section_element, int(element_index), element_oder, bigbro_node_id, parent_node_id, parent_node_level)
                    if self_node_id is not None:
                        bigbro_node_id = self_node_id
                else:
                    raise Exception(f'element_type {element_type} is not supported')

        return node_id

    @staticmethod
    def add_cell_node(graph: DocumentGraph, analyze_result, pdf_name, page, table_idx, cell, cell_idx, element_order, bigbro_node_id, parent_node_id, parent_node_level):
        node_id = DocumentGraph.generate_node_id(pdf_name, page, f'table_{table_idx}_cell', cell_idx)
        node_level = f"{parent_node_level}.{element_order}"
        if graph.has_node(node_id):
            return None
        assert len(cell['boundingRegions']) == 1, 'cell boundingRegions size is not 1'
        polygon = cell.bounding_regions[0].polygon
        bbox = [polygon[0], polygon[1], polygon[4], polygon[5]]
        if len(cell['spans']) == 0:
            content_offset = None
            content_length = 0
        else:
            content_offset = cell['spans'][0]['offset']
            content_length = cell['spans'][0]['length']
        attrs = {'filename':pdf_name, 'page': page, 'element_index': cell_idx, 'bbox': bbox, 'content': cell.content,
                 'cell_row_index':cell.row_index, 'cell_column_index':cell.column_index,
                 'content_offset': content_offset, 'content_length': content_length}
        graph.add_node_with_attrs(node_id, node_type='cell', node_level=node_level, attrs=attrs)
        if bigbro_node_id is not None:
            graph.add_edge_with_type(bigbro_node_id, node_id, {'relation': 'younger'})
            graph.add_edge_with_type(node_id, bigbro_node_id, {'relation': 'older'})
        if parent_node_id is not None:
            graph.add_edge_with_type(parent_node_id, node_id, {'relation': 'child'})
            graph.add_edge_with_type(node_id, parent_node_id, {'relation': 'parent'})
        return node_id
    
    def graph_to_dataframe(self, graph: nx.Graph):
        """
        Convert the DocumentGraph to a pandas DataFrame.
        
        Args:
            graph (DocumentGraph): The graph to convert
            
        Returns:
            pd.DataFrame: DataFrame containing node information and relationships
        """
        rows = []
        node_types_count = {}
        
        for node in graph.nodes():
            # Get all node attributes
            node_data = graph.nodes[node].copy()
            
            # Count node types
            node_type = node_data.get('node_type', 'unknown')
            node_types_count[node_type] = node_types_count.get(node_type, 0) + 1
            
            # Get the base attributes
            row = {
                'node_id': node,
                **node_data
            }
            
            # Get relationships (edges)
            relationships = []
            relationship_types = []
            for _, neighbor, edge_data in graph.edges(node, data=True):
                relationships.append(neighbor)
                relationship_types.append(edge_data.get('relation', ''))
            
            row['connected_nodes'] = relationships
            row['relationship_types'] = relationship_types
            
            rows.append(row)
        
        return pd.DataFrame(rows)
    
    def graph_to_content_bbox_arrays(self, graph: nx.Graph):
        """
        Convert the graph to two arrays of (content, bbox) tuples based on node_type.
        Bbox is formatted as '@@page\tx1\t{y1}\tx2\ty2##'.
        
        Args:
            graph (nx.Graph): The input graph to process
            
        Returns:
            tuple: Two arrays: 
                - sections: List of (content, bbox) tuples for nodes where node_type != 'tables'
                - table_array: List of (content, bbox) tuples for nodes where node_type == 'tables'
        """
        sections = []
        # Get table bboxes to exclude from sections
        table_bboxes = []
        for node in graph.nodes():
            node_data = graph.nodes[node]
            node_type = node_data.get('node_type', '')
            if node_type == 'table':
                bbox = node_data.get('bbox', '')
                page = node_data.get('page', '')
                if bbox and len(bbox) == 4 and page:
                    table_bboxes.append((page, bbox))
        
        for node in graph.nodes():
            node_data = graph.nodes[node]
            node_type = node_data.get('node_type', '')
            content = node_data.get('content', '')
            bbox = node_data.get('bbox', '')
            page = node_data.get('page', '')
            
            if node_type == 'table' or node_type == 'cell':
                continue
            
            # Check if this section overlaps with any table bbox
            is_in_table_area = False
            if bbox and len(bbox) == 4 and page:
                section_x_min, section_y_min, section_x_max, section_y_max = bbox
                
                for table_page, table_bbox in table_bboxes:
                    if table_page == page and len(table_bbox) == 4:
                        table_x_min, table_y_min, table_x_max, table_y_max = table_bbox
                        
                        # Check if section is completely within table area
                        if (section_x_min >= table_x_min and section_x_max <= table_x_max and
                            section_y_min >= table_y_min and section_y_max <= table_y_max):
                            is_in_table_area = True
                            break
            
            if is_in_table_area:
                continue
            
            # Format bbox
            formatted_bbox = ''
            if bbox and page:
                try:
                    if len(bbox) == 4:
                        # Format as @@page\tx1\ty1\tx2\ty2##
                        formatted_bbox = f"@@{page}\t{bbox[0]:.1f}\t{bbox[1]:.1f}\t{bbox[2]:.1f}\t{bbox[3]:.1f}##"
                except (ValueError, SyntaxError):
                    # If bbox parsing fails, keep empty string
                    formatted_bbox = ''
            
            # Create tuple and append to appropriate array based on node_type
            if len(formatted_bbox) > 0:
                content_bbox_tuple = (content, formatted_bbox)
                sections.append(content_bbox_tuple)
        
        return sections
    
    def convert_base64_to_image(self, image_base64):
        # Convert base64 to image if provided
        if image_base64:
            try:
                # Remove header if present (e.g., "data:image/jpeg;base64,")
                if "base64," in image_base64:
                    image_base64 = image_base64.split("base64,")[1]
                
                image_data = base64.b64decode(image_base64)
                self.original_image.append(Image.open(BytesIO(image_data)))
            except Exception as e:
                print(f"Error decoding image: {e}")
    
    def remove_tag(self, txt):
        return re.sub(r"@@[\t0-9.-]+?##", "", txt)
    
    def process_tables(self, df, image, page_number=1, analyze_result=None):
        """
        Process all table data and extract tables with their images
        using table positions to determine relevant content ranges
        
        Args:
            df: DataFrame containing node information
            image: PIL Image object
            page_number: Page number of the document (default=1)
        
        Returns:
            List of tuples containing (image, html_table, bbox)
        """
        
        # Convert relationship_types from string to list if needed
        df_copy = df.copy()
        
        # Parse relationship_types strings to actual lists
        def parse_relationship_types(rel_str):
            if isinstance(rel_str, str):
                try:
                    return ast.literal_eval(rel_str)
                except:
                    return []
            return rel_str
        
        df_copy['relationship_types'] = df_copy['relationship_types'].apply(parse_relationship_types)
        
        # Parse bbox strings to actual lists
        def parse_bbox(bbox_str):
            if isinstance(bbox_str, str):
                try:
                    return ast.literal_eval(bbox_str)
                except:
                    return [0, 0, 0, 0]
            return bbox_str
        
        df_copy['bbox'] = df_copy['bbox'].apply(parse_bbox)
        
        # Find all tables in the DataFrame
        table_rows = df_copy[df_copy['node_type'] == 'table']
        
        if table_rows.empty:
            return []
        
        # Get the indices of table rows
        table_indices = table_rows.index.tolist()
        # Process each table and collect results
        all_tables_result = []
        
        for i, table_idx in enumerate(table_indices):
            
            # Define the range for this table - EXPANDED SEARCH
            # Start is current table index - 5 (to include more rows before the table)
            start_idx = max(0, table_idx - 5)
            
            # If there's only one table or this is the last table, set end_idx to the end of DataFrame
            if len(table_indices) == 1 or i == len(table_indices) - 1:
                end_idx = len(df_copy) - 1
            else:
                # If not the last table, end at the row before the next table - 1
                end_idx = table_indices[i + 1] - 2
            
            # Make sure the range is valid
            if start_idx > end_idx:
                continue
            
            # Extract the section for this table
            section_df = df_copy.loc[start_idx:end_idx]
            
            # Get the table node
            table_node = table_rows.loc[table_idx].to_dict()
            table_page = int(table_node.get('page', page_number))  # Use table's page number
            table_bbox = table_node.get('bbox', [0, 0, 0, 0])
            row_count = int(table_node.get('row_count', 0))
            column_count = int(table_node.get('column_count', 0))
            
            # Check if this table needs expanded search based on certain conditions
            needs_expanded_search = False
            
            # Condition 1: Check if table has large dimensions but few cells found in section
            section_cells = section_df[(section_df['node_type'] == 'cell') & (section_df['page'] == table_page)]
            section_cells_count = len(section_cells)
            expected_cells = row_count * column_count
            
            # If we have a large table but found very few cells in section, use expanded search
            if expected_cells > 6 and section_cells_count < expected_cells * 0.5:
                needs_expanded_search = True
            
            # Condition 2: Check if table has empty cells in first row (indicating incomplete detection)
            if not needs_expanded_search and section_cells_count > 0:
                valid_section_cells = section_cells.dropna(subset=['cell_row_index', 'cell_column_index'])
                if not valid_section_cells.empty:
                    first_row_cells = valid_section_cells[valid_section_cells['cell_row_index'] == 0]
                    if len(first_row_cells) < column_count:
                        needs_expanded_search = True
            
            # Condition 3: Check if table has cells with missing row/column indices
            if not needs_expanded_search and section_cells_count > 0:
                invalid_section_cells = section_cells[section_cells['cell_row_index'].isna() | section_cells['cell_column_index'].isna()]
                if len(invalid_section_cells) > 0:
                    needs_expanded_search = True
            
            if needs_expanded_search:
                all_cells_for_page = df_copy[(df_copy['node_type'] == 'cell') & (df_copy['page'] == table_page)]
                
                # Filter cells that belong to this specific table based on bbox overlap
                table_x_min, table_y_min, table_x_max, table_y_max = table_bbox
                
                table_cells = []
                for idx, (_, cell) in enumerate(all_cells_for_page.iterrows()):
                    cell_bbox = cell.get('bbox', [])
                    if len(cell_bbox) == 4:
                        cell_x_min, cell_y_min, cell_x_max, cell_y_max_cell = cell_bbox
                        
                        # Check if cell overlaps significantly with table bbox
                        overlap_x = max(0, min(cell_x_max, table_x_max) - max(cell_x_min, table_x_min))
                        overlap_y = max(0, min(cell_y_max_cell, table_y_max) - max(cell_y_min, table_y_min))
                        
                        # Calculate overlap percentage
                        cell_width = cell_x_max - cell_x_min
                        cell_height = cell_y_max_cell - cell_y_min
                        overlap_percentage = (overlap_x * overlap_y) / (cell_width * cell_height) if cell_width * cell_height > 0 else 0
                        
                        # Only include cells that have significant overlap with table bbox
                        if overlap_percentage > 0.3:  # 30% overlap threshold
                            table_cells.append(cell)
                
                # Convert back to DataFrame
                if table_cells:
                    table_cells = pd.DataFrame(table_cells)
                    
                    # Sort cells by position (top to bottom, left to right)
                    table_cells = table_cells.sort_values(['bbox'], key=lambda x: x.apply(lambda bbox: bbox[1] if len(bbox) == 4 else 0))
                else:
                    table_cells = pd.DataFrame()
            else:
                # Use section-based search (original approach)
                table_cells = section_df[(section_df['node_type'] == 'cell') & (section_df['page'] == table_page)]
            
            # Table properties already defined above
            
            # ANALYZE ACTUAL TABLE STRUCTURE FROM CELLS
            valid_cells_for_analysis = table_cells.dropna(subset=['cell_row_index', 'cell_column_index'])
            
            if not valid_cells_for_analysis.empty:
                actual_row_indices = valid_cells_for_analysis['cell_row_index'].unique()
                actual_col_indices = valid_cells_for_analysis['cell_column_index'].unique()
                
                # Update row_count and column_count based on actual data
                if len(actual_row_indices) > 0:
                    actual_row_count = max(actual_row_indices) + 1
                else:
                    actual_row_count = row_count
                
                if len(actual_col_indices) > 0:
                    actual_column_count = max(actual_col_indices) + 1
                else:
                    actual_column_count = column_count
                
                # Use actual counts if they're different from table node
                if actual_row_count != row_count or actual_column_count != column_count:
                    row_count = actual_row_count
                    column_count = actual_column_count
            
            # ESTIMATE MISSING INDICES FOR CELLS WITHOUT ROW/COLUMN INDICES
            cells_without_indices = table_cells[table_cells['cell_row_index'].isna() | table_cells['cell_column_index'].isna()]
            
            if not cells_without_indices.empty:
                # Get table bbox for estimation
                table_x_min, table_y_min, table_x_max, table_y_max = table_bbox
                table_width = table_x_max - table_x_min
                table_height = table_y_max - table_y_min
                
                # Calculate estimated cell dimensions
                col_width = table_width / column_count
                row_height = table_height / row_count
                
                estimated_cells = []
                for idx, (_, cell) in enumerate(cells_without_indices.iterrows()):
                    cell_bbox = cell.get('bbox', [])
                    if len(cell_bbox) == 4:
                        cell_x_min, cell_y_min, cell_x_max, cell_y_max_cell = cell_bbox
                        
                        # Estimate column index based on x position
                        relative_x = cell_x_min - table_x_min
                        estimated_col = int(relative_x / col_width)
                        estimated_col = max(0, min(estimated_col, column_count - 1))
                        
                        # Estimate row index based on y position
                        relative_y = cell_y_min - table_y_min
                        estimated_row = int(relative_y / row_height)
                        estimated_row = max(0, min(estimated_row, row_count - 1))
                        
                        # Update cell with estimated indices
                        cell['cell_row_index'] = estimated_row
                        cell['cell_column_index'] = estimated_col
                        estimated_cells.append(cell)
                
                # Add estimated cells to valid cells
                if estimated_cells:
                    estimated_df = pd.DataFrame(estimated_cells)
                    valid_cells_for_analysis = pd.concat([valid_cells_for_analysis, estimated_df], ignore_index=True)
                    
                    # Update table_cells with estimated indices
                    for idx, cell in estimated_cells:
                        table_cells.loc[idx, 'cell_row_index'] = cell['cell_row_index']
                        table_cells.loc[idx, 'cell_column_index'] = cell['cell_column_index']
            
            if row_count == 0 or column_count == 0:
                continue
            
            # Get all cells associated with this table's page within the section
            table_cells = section_df[(section_df['node_type'] == 'cell') & 
                                (section_df['page'] == table_page)]
            
            # Filter out cells that don't have row and column indices
            valid_cells = table_cells.dropna(subset=['cell_row_index', 'cell_column_index'])
            
            # Show cells that were filtered out
            invalid_cells = table_cells[table_cells['cell_row_index'].isna() | table_cells['cell_column_index'].isna()]
            
            # Try to estimate missing row/column indices for invalid cells
            if not invalid_cells.empty and not valid_cells.empty:
                # Use table bbox coordinates already defined above
                
                estimated_cells = []
                for idx, (_, cell) in enumerate(invalid_cells.iterrows()):
                    cell_bbox = cell.get('bbox', [])
                    if len(cell_bbox) == 4:
                        cell_x_min, cell_y_min, cell_x_max, cell_y_max = cell_bbox
                        
                        # Estimate column index based on x position
                        relative_x = cell_x_min - table_x_min
                        estimated_col = int(relative_x / col_width)
                        estimated_col = max(0, min(estimated_col, column_count_int - 1))
                        
                        # Estimate row index based on y position
                        relative_y = cell_y_min - table_y_min
                        estimated_row = int(relative_y / row_height)
                        estimated_row = max(0, min(estimated_row, row_count_int - 1))
                        
                        # Create estimated cell
                        estimated_cell = cell.copy()
                        estimated_cell['cell_row_index'] = estimated_row
                        estimated_cell['cell_column_index'] = estimated_col
                        estimated_cells.append(estimated_cell)
                
                # Add estimated cells to valid cells
                if estimated_cells:
                    estimated_df = pd.DataFrame(estimated_cells)
                    valid_cells = pd.concat([valid_cells, estimated_df], ignore_index=True)
            
            # ADVANCED SEARCH: Only run if we used expanded search and still have missing cells
            if needs_expanded_search:
                # Get table bbox coordinates for overlap calculation
                table_x_min, table_y_min, table_x_max, table_y_max = table_bbox
                table_width = table_x_max - table_x_min
                table_height = table_y_max - table_y_min
                
                # Calculate column width and row height for estimation
                col_width = table_width / column_count
                row_height = table_height / row_count
                
                # Get all cells for this page that are not already in table_cells
                all_page_cells = df_copy[(df_copy['node_type'] == 'cell') & (df_copy['page'] == table_page)]
                remaining_cells = all_page_cells[~all_page_cells.index.isin(table_cells.index)]
                
                # Analyze remaining cells to see if they might belong to this table
                potential_table_cells = []
                for idx, (_, cell) in enumerate(remaining_cells.iterrows()):
                    cell_bbox = cell.get('bbox', [])
                    if len(cell_bbox) == 4:
                        cell_x_min, cell_y_min, cell_x_max, cell_y_max = cell_bbox
                        
                        # Check if cell overlaps with table bbox
                        overlap_x = max(0, min(cell_x_max, table_x_max) - max(cell_x_min, table_x_min))
                        overlap_y = max(0, min(cell_y_max, table_y_max) - max(cell_y_min, table_y_min))
                        
                        # Calculate overlap percentage
                        cell_width = cell_x_max - cell_x_min
                        cell_height = cell_y_max - cell_y_min
                        overlap_percentage = (overlap_x * overlap_y) / (cell_width * cell_height) if cell_width * cell_height > 0 else 0
                        
                        # Only include cells with significant overlap (50% threshold for advanced search)
                        if overlap_percentage > 0.5:
                            # Only estimate position if Azure AI didn't provide row/column indices
                            existing_row = cell.get('cell_row_index')
                            existing_col = cell.get('cell_column_index')
                            
                            if existing_row is not None and existing_col is not None:
                                # Use Azure AI's provided indices
                                estimated_row = int(existing_row)
                                estimated_col = int(existing_col)
                            else:
                                # Estimate position only if Azure AI didn't provide indices
                                relative_x = cell_x_min - table_x_min
                                estimated_col = int(relative_x / col_width)
                                estimated_col = max(0, min(estimated_col, column_count_int - 1))
                                
                                relative_y = cell_y_min - table_y_min
                                estimated_row = int(relative_y / row_height)
                                estimated_row = max(0, min(estimated_row, row_count_int - 1))
                            
                            # Add to potential cells
                            potential_cell = cell.copy()
                            potential_cell['cell_row_index'] = estimated_row
                            potential_cell['cell_column_index'] = estimated_col
                            potential_table_cells.append(potential_cell)
                
                # Add potential cells to valid cells
                if potential_table_cells:
                    potential_df = pd.DataFrame(potential_table_cells)
                    valid_cells = pd.concat([valid_cells, potential_df], ignore_index=True)
            
            if valid_cells.empty:
                continue
            
            # Convert indices to integers
            valid_cells['cell_row_index'] = valid_cells['cell_row_index'].astype(int)
            valid_cells['cell_column_index'] = valid_cells['cell_column_index'].astype(int)
            
            # Convert to records for easier processing
            cell_records = valid_cells.to_dict('records')
            
            # Create matrix for cells based on row_count and column_count from table node
            # Convert to int to avoid numpy.float64 issues
            row_count_int = int(row_count)
            column_count_int = int(column_count)
            table_matrix = [['' for _ in range(column_count_int)] for _ in range(row_count_int)]
            
            # Convert to records for easier processing
            cell_records = valid_cells.to_dict('records')
            
            # Fill matrix with cell contents and images
            filled_positions = set()
            for cell in cell_records:
                row_idx = int(cell['cell_row_index'])
                col_idx = int(cell['cell_column_index'])
                if 0 <= row_idx < row_count_int and 0 <= col_idx < column_count_int:
                    cell_content = cell.get('content', '')
                   
                    # NEW APPROACH: Check if any figures overlap with this cell
                    cell_bbox = cell.get('bbox', [])
                    if len(cell_bbox) == 4:
                        cell_x1, cell_y1, cell_x2, cell_y2 = cell_bbox
                        # Check if any figure overlaps with this cell
                        if analyze_result.figures:  # Check if figures exist before iterating
                            for figure_idx, figure in enumerate(analyze_result.figures):
                                # Get figure bounding box from Azure Document AI structure
                                if hasattr(figure, 'bounding_regions') and figure.bounding_regions:
                                    polygon = figure.bounding_regions[0].polygon
                                    if len(polygon) >= 8:  # At least 4 points (x,y pairs)
                                        # Convert polygon to bbox
                                        figure_x_coords = [polygon[i] for i in range(0, len(polygon), 2)]
                                        figure_y_coords = [polygon[i+1] for i in range(0, len(polygon), 2)]
                                        figure_x1, figure_x2 = min(figure_x_coords), max(figure_x_coords)
                                        figure_y1, figure_y2 = min(figure_y_coords), max(figure_y_coords)
                                    
                                    # Check overlap
                                    if (figure_x1 < cell_x2 and figure_x2 > cell_x1 and 
                                        figure_y1 < cell_y2 and figure_y2 > cell_y1):
                                        print(f"DEBUG: Found overlapping figure {figure_idx} in cell ({row_idx}, {col_idx})")
                                        try:
                                            # Crop image from figure bbox
                                            figure_image = image.crop([figure_x1, figure_y1, figure_x2, figure_y2])
                                            # Convert to base64 for storage
                                            import base64
                                            from io import BytesIO
                                            buffer = BytesIO()
                                            figure_image.save(buffer, format='JPEG')
                                            img_base64 = base64.b64encode(buffer.getvalue()).decode()
                                            # Add image HTML to cell content
                                            cell_content += f" <img src='data:image/jpeg;base64,{img_base64}' style='max-width:100px;max-height:100px;' />"
                                            print(f"DEBUG: Added figure image to cell ({row_idx}, {col_idx})")
                                            break  # Only add first overlapping figure
                                        except Exception as e:
                                            print(f"DEBUG: Failed to crop figure image for cell ({row_idx}, {col_idx}): {e}")
                    
                    table_matrix[row_idx][col_idx] = cell_content
                    filled_positions.add((row_idx, col_idx))
            
            # Show empty positions
            empty_positions = []
            for row in range(row_count_int):
                for col in range(column_count_int):
                    if (row, col) not in filled_positions:
                        empty_positions.append((row, col))
            
            # SIMPLE APPROACH: Keep original table structure
            # Don't modify the table structure - just use what Azure AI detected
            
            # ESTIMATE MISSING DATA CELLS
            # SIMPLE APPROACH: Keep empty cells empty
            
            # Don't fill empty cells - keep them as empty strings
            empty_cells = []
            for row in range(row_count_int):
                for col in range(column_count_int):
                    if table_matrix[row][col] == '':
                        empty_cells.append((row, col))
            
            # Build HTML table
            html_table = "<table>\n"
            for row in table_matrix:
                html_table += "<tr>"
                for cell_content in row:
                    html_table += f"<td>{cell_content if cell_content else ''}</td>"
                html_table += "</tr>\n"
            html_table += "</table>"
            
            # Add result to tables list
            bbox_info = [(table_page, *table_bbox)]
            
            try:
                table_image = image.crop(table_bbox)
            except Exception as e:
                table_image = image  # Use original image as fallback
            
            result_tuple = ((table_image, html_table), bbox_info)
            all_tables_result.append(result_tuple)
        
        return all_tables_result
    
    def get_result_all_document(self, images, file_path, callback=None, **kwargs):
        from api.db.services.task_service import TaskService
        def cancel_if_requested():
            doc_id = kwargs.get("doc_id")
            if doc_id and TaskService.do_cancel_by_docid(doc_id):
                if callback:
                    callback(-1, "Pdf __Call__  canceled by user.")
                print("Pdf __Call__ by user.")
                raise Exception("Pdf __Call__  canceled by user.")
            
        sections_all = []
        tables_all = []
        # print(f"==========Debug : Starting to process images for file {file_path} have {len(images)} pages")
        for idx, image in enumerate(images):
            cancel_if_requested()
            # print("==========Debug : Processing page", idx + 1)
            res = self.analyze_document(image_to_base64(image), file_path, page=idx+1)
            print("==========Debug : Finished processing page", idx + 1)
            print("==========Debug: res value here", res)
            sections = self.graph_to_content_bbox_arrays(res.graph)
            print("==========Debug : Extracted sections and tables from page", idx + 1)
            # get content table
            df_raw = self.graph_to_dataframe(res.graph)
            print("==========Debug : Converted graph to DataFrame for page", idx + 1)
            df = df_raw[(df_raw["node_type"] == "cell") | (df_raw["node_type"] == "table")]
            
            # Store DataFrame in memory for processing (no file saving)
            if not df.empty:
                # Store for potential advanced processing without saving to disk
                print(f"==========Debug : Found {len(df)} table/cell nodes on page {idx + 1}")
            else:
                print(f"==========Debug : No table/cell nodes found on page {idx + 1}")
            
            self.convert_base64_to_image(image_to_base64(image))
            print("==========Debug : Converted base64 image for page", idx + 1)
            tables = self.process_tables(df, image, page_number=idx+1, analyze_result=res.analyze_result)
            print("==========Debug : Processed tables for page", idx + 1)
            
            sections_all += sections
            tables_all += tables
            if callback:
                callback(prog=0.3+ 0.1*(idx + 1)/ len(images), msg="")
        
        return sections_all, tables_all

    def graph_to_content(self, graph: nx.Graph):
        """
        Convert the DocumentGraph to a pandas DataFrame.
        
        Args:
            graph (DocumentGraph): The graph to convert
            
        Returns:
            pd.DataFrame: DataFrame containing node information and relationships
        """
        rows = []
        for node in graph.nodes():
            # Get all node attributes
            node_data = graph.nodes[node].copy()
            
            # Get the base attributes
            row = {
                'node_id': node,
                **node_data
            }
            
            # Get relationships (edges)
            relationships = []
            relationship_types = []
            for _, neighbor, edge_data in graph.edges(node, data=True):
                relationships.append(neighbor)
                relationship_types.append(edge_data.get('relation', ''))
            
            row['connected_nodes'] = relationships
            row['relationship_types'] = relationship_types
            
            rows.append(row)
        df = pd.DataFrame(rows)
        if 'content' in df.columns:
            content_series = df['content'].dropna()
            content_string = ' '.join(str(content) for content in content_series if content)
            return content_string.strip()
        return ""
    


# if __name__ == "__main__":
    
#     from pdf2image import convert_from_path
#     def pdf_to_images(pdf_path):
#         # Convert the PDF to images
#         images = convert_from_path(pdf_path, dpi=300)

#         return images
#     file_path = r"/home/akemi/archaic_agent/logs/filetest/MIeCO2三校.pdf"
#     azure_api_key = "1b7766d99a6143c79bece55eab69224c"
#     azure_api_base = "https://archaic-poc.cognitiveservices.azure.com/"
#     azure_model_id = "prebuilt-layout"
    
#     images = pdf_to_images(file_path)
#     azure_ocr = AzureDocumentAI(base_url=azure_api_base, key=azure_api_key, model_id=azure_model_id)
    
#     sections_all = []
#     table_array_all = []
    
#     for idx, image in enumerate(images):
#         res = azure_ocr.analyze_document(image, file_path, page=idx+1)
        
#         sections, table_array = azure_ocr.graph_to_content_bbox_arrays(res.graph)
    
#     # res_df.to_csv('/home/akemi/archaic_agent/logs/filetest/res_azure_df.csv', index=False)
    
#     print('sections: ', sections)
#     print('-'*70)
#     print('table_array: ', table_array)
    