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

import logging
from tika import parser
from io import BytesIO
from docx import Document
from timeit import default_timer as timer
import re
import json
import ast
from deepdoc.parser.pdf_parser import PlainParser
from rag.nlp import rag_tokenizer, naive_merge, tokenize_table, tokenize_chunks, find_codec, concat_img, \
    naive_merge_docx, tokenize_chunks_docx
from deepdoc.parser import PdfParser, ExcelParser, DocxParser, HtmlParser, JsonParser, MarkdownParser, TxtParser
from rag.utils import num_tokens_from_string, pdf_to_images
from PIL import Image
from functools import reduce
from markdown import markdown
from docx.image.exceptions import UnrecognizedImageError, UnexpectedEndOfFileError, InvalidImageStreamError

# model OCR
from rag.llm.documentai_model import BaseOCR
from api.db.services.llm_service import LLMFactoriesService, TenantLLMService, LLMService

# LangChain text splitters
from langchain_text_splitters import (
    TokenTextSplitter,
    RecursiveCharacterTextSplitter,
    MarkdownHeaderTextSplitter,
    HTMLHeaderTextSplitter,
    CharacterTextSplitter
)

class Docx(DocxParser):
    def __init__(self):
        pass

    def get_picture(self, document, paragraph):
        img = paragraph._element.xpath('.//pic:pic')
        if not img:
            return None
        img = img[0]
        embed = img.xpath('.//a:blip/@r:embed')[0]
        related_part = document.part.related_parts[embed]
        try:
            image_blob = related_part.image.blob
        except UnrecognizedImageError:
            logging.info("Unrecognized image format. Skipping image.")
            return None
        except UnexpectedEndOfFileError:
            logging.info("EOF was unexpectedly encountered while reading an image stream. Skipping image.")
            return None
        except InvalidImageStreamError:
            logging.info("The recognized image stream appears to be corrupted. Skipping image.")
            return None
        try:
            image = Image.open(BytesIO(image_blob)).convert('RGB')
            return image
        except Exception:
            return None

    def __clean(self, line):
        line = re.sub(r"\u3000", " ", line).strip()
        return line

    def __call__(self, filename, binary=None, from_page=0, to_page=100000):
        self.doc = Document(
            filename) if not binary else Document(BytesIO(binary))
        pn = 0
        lines = []
        last_image = None
        for p in self.doc.paragraphs:
            if pn > to_page:
                break
            if from_page <= pn < to_page:
                if p.text.strip():
                    if p.style and p.style.name == 'Caption':
                        former_image = None
                        if lines and lines[-1][1] and lines[-1][2] != 'Caption':
                            former_image = lines[-1][1].pop()
                        elif last_image:
                            former_image = last_image
                            last_image = None
                        lines.append((self.__clean(p.text), [former_image], p.style.name))
                    else:
                        current_image = self.get_picture(self.doc, p)
                        image_list = [current_image]
                        if last_image:
                            image_list.insert(0, last_image)
                            last_image = None
                        lines.append((self.__clean(p.text), image_list, p.style.name if p.style else ""))
                else:
                    if current_image := self.get_picture(self.doc, p):
                        if lines:
                            lines[-1][1].append(current_image)
                        else:
                            last_image = current_image
            for run in p.runs:
                if 'lastRenderedPageBreak' in run._element.xml:
                    pn += 1
                    continue
                if 'w:br' in run._element.xml and 'type="page"' in run._element.xml:
                    pn += 1
        new_line = [(line[0], reduce(concat_img, line[1]) if line[1] else None) for line in lines]

        tbls = []
        for tb in self.doc.tables:
            html = "<table>"
            for r in tb.rows:
                html += "<tr>"
                i = 0
                while i < len(r.cells):
                    span = 1
                    c = r.cells[i]
                    for j in range(i + 1, len(r.cells)):
                        if c.text == r.cells[j].text:
                            span += 1
                            i = j
                        else:
                            break
                    i += 1
                    html += f"<td>{c.text}</td>" if span == 1 else f"<td colspan='{span}'>{c.text}</td>"
                html += "</tr>"
            html += "</table>"
            tbls.append(((None, html), ""))
        return new_line, tbls


class Pdf(PdfParser):
    def __call__(self, filename, binary=None, from_page=0,
                 to_page=100000, zoomin=3, callback=None):
        start = timer()
        first_start = start
        callback(msg="OCR started")
        self.__images__(
            filename if not binary else binary,
            zoomin,
            from_page,
            to_page,
            callback
        )
        callback(msg="OCR finished ({:.2f}s)".format(timer() - start))
        logging.info("OCR({}~{}): {:.2f}s".format(from_page, to_page, timer() - start))

        start = timer()
        self._layouts_rec(zoomin)
        callback(0.63, "Layout analysis ({:.2f}s)".format(timer() - start))

        start = timer()
        self._table_transformer_job(zoomin)
        callback(0.65, "Table analysis ({:.2f}s)".format(timer() - start))

        start = timer()
        self._text_merge()
        callback(0.67, "Text merged ({:.2f}s)".format(timer() - start))
        tbls = self._extract_table_figure(True, zoomin, True, True)
        # self._naive_vertical_merge()
        self._concat_downward()
        # self._filter_forpages()

        logging.info("layouts cost: {}s".format(timer() - first_start))
        return [(b["text"], self._line_tag(b, zoomin))
                for b in self.boxes], tbls
        
class Pdf_Custom(BaseOCR):
    def __call__(self, filename, binary=None, from_page=0,
                 to_page=100000, zoomin=3, callback=None):
        start = timer()
        first_start = start
        callback(msg="OCR started")
        self.__images__(
            filename if not binary else binary,
            zoomin,
            from_page,
            to_page,
            callback
        )
        sections_all = []
        tables_all = []
        if self.model_factory == 'Azure AI Document Intelligence':
            sections_all, tables_all = self._ocr.get_result_all_document(self.page_images, self.filename)
        else:
            print('Run Google OCR!!!!!!!!!!!!!!!!!!')
            sections_all, tables_all = self._ocr.analyze_document(self.page_images, self.filename)
        callback(msg="OCR finished ({:.2f}s)".format(timer() - start))
        logging.info("OCR({}~{}): {:.2f}s".format(from_page, to_page, timer() - start))
        return sections_all, tables_all


class Markdown(MarkdownParser):
    def __call__(self, filename, binary=None):
        if binary:
            encoding = find_codec(binary)
            txt = binary.decode(encoding, errors="ignore")
        else:
            with open(filename, "r") as f:
                txt = f.read()
        remainder, tables = self.extract_tables_and_remainder(f'{txt}\n')
        sections = []
        tbls = []
        for sec in remainder.split("\n"):
            if num_tokens_from_string(sec) > 3 * self.chunk_token_num:
                sections.append((sec[:int(len(sec) / 2)], ""))
                sections.append((sec[int(len(sec) / 2):], ""))
            else:
                if sec.strip().find("#") == 0:
                    sections.append((sec, ""))
                elif sections and sections[-1][0].strip().find("#") == 0:
                    sec_, _ = sections.pop(-1)
                    sections.append((sec_ + "\n" + sec, ""))
                else:
                    sections.append((sec, ""))

        for table in tables:
            tbls.append(((None, markdown(table, extensions=['markdown.extensions.tables'])), ""))
        return sections, tbls


def create_text_splitter(file_type, chunk_size=128, chunk_overlap=0, delimiters=None, splitter_type="TokenTextSplitter", **kwargs):
    """
    Create appropriate text splitter based on file type
    """
    # Default delimiters if not provided
    if delimiters is None:
        delimiters = "\n!?。；！？"
    
    # Parse delimiters string into list
    if isinstance(delimiters, str):
        # Handle escaped characters like \n
        delimiters = delimiters.replace("\\n", "\n")
        separators = [delimiters] if len(delimiters) == 1 else list(delimiters)
    else:
        separators = delimiters
    
    if splitter_type == "TokenTextSplitter":
        return TokenTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap
        )
    
    if file_type in ['txt', 'py', 'js', 'java', 'c', 'cpp', 'h', 'php', 'go', 'ts', 'sh', 'cs', 'kt', 'sql']:
        # For code files, use RecursiveCharacterTextSplitter
        return RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=separators + ["\n\n", "\n", " ", ""]
        )
    elif file_type in ['md', 'markdown']:
        # For markdown, use MarkdownHeaderTextSplitter
        headers_to_split_on = [
            ("#", "Header 1"),
            ("##", "Header 2"),
            ("###", "Header 3"),
            ("####", "Header 4"),
        ]
        return MarkdownHeaderTextSplitter(headers_to_split_on=headers_to_split_on)
    elif file_type in ['html', 'htm']:
        # For HTML, use RecursiveCharacterTextSplitter instead of HTMLHeaderTextSplitter
        # to avoid too many small chunks
        # Adjust chunk_size for HTML to create fewer, larger chunks
        adjusted_chunk_size = max(chunk_size * 3, 3000)  # At least 3000 characters
        return RecursiveCharacterTextSplitter(
            chunk_size=adjusted_chunk_size,
            chunk_overlap=chunk_overlap,
            separators=separators + ["\n\n", "\n", " ", ""]
        )
    elif file_type == 'json':
        # For JSON, use TokenTextSplitter
        return TokenTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap
        )
    else:
        # Default to RecursiveCharacterTextSplitter
        return RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=separators + ["\n\n", "\n", " ", ""]
        )


def chunk(filename, binary=None, from_page=0, to_page=100000,
                        lang="Chinese", callback=None, **kwargs):
    """
    chunk function using langchain-text-splitters
    Supported file formats are docx, pdf, excel, txt, md, html, json.
    """
    
    is_english = lang.lower() == "english"
    parser_config = kwargs.get(
        "parser_config", {
            "chunk_token_num": 1000, 
            "token_overlap": 100,
            "delimiter": "\n!?。；！？", 
            "layout_recognize": "DeepDOC"
        })
    
    tenant_id = kwargs.get("tenant_id")
    doc = {
        "docnm_kwd": filename,
        "title_tks": rag_tokenizer.tokenize(re.sub(r"\.[a-zA-Z]+$", "", filename))
    }
    doc["title_sm_tks"] = rag_tokenizer.fine_grained_tokenize(doc["title_tks"])
    res = []
    
    # Get file extension
    file_extension = re.search(r"\.([a-zA-Z]+)$", filename, re.IGNORECASE)
    file_type = file_extension.group(1).lower() if file_extension else "txt"
    
    # Get parameters
    chunk_size = int(parser_config.get("chunk_token_num", 1000))
    chunk_overlap = int(parser_config.get("token_overlap", 100))
    
    
    splitter_type = "TokenTextSplitter"  # Text Splitter = Token-based
    
    # Create text splitter
    text_splitter = create_text_splitter(
        file_type, 
        chunk_size, 
        chunk_overlap, 
        delimiters,
        splitter_type,
        **kwargs
    )
    
    pdf_parser = None
    sections = []
    tables = []
    
    if re.search(r"\.docx$", filename, re.IGNORECASE):
        callback(0.1, "Start to parse DOCX.")
        sections, tables = Docx()(filename, binary)
        res = tokenize_table(tables, doc, is_english)
        callback(0.8, "Finish parsing DOCX.")

    elif re.search(r"\.pdf$", filename, re.IGNORECASE):
        callback(0.1, "Start to parse PDF.")
        pdf_parser_config = parser_config.get("file_type_parsers", {}).get("pdf", "pdfplumber-OCR")
        
        if "Azure AI Document Intelligence" in pdf_parser_config:
            model_id, model_factory = split_layout_recognize(pdf_parser_config)
            for obj in TenantLLMService.query(tenant_id=tenant_id, model_type="documentai", llm_name=model_id):
                obj = obj.to_dict()
                azure_api_key = obj["api_key"]
                azure_api_base = obj["api_base"]
                azure_model_id = model_id
                pdf_parser = Pdf_Custom(model_factory=model_factory, filename=filename, key=azure_api_key, 
                                       model_id=azure_model_id, base_url=azure_api_base)
                sections, tables = pdf_parser(filename if not binary else binary, from_page=from_page, 
                                            to_page=to_page, callback=callback)
        elif "google-vision-ocr" in pdf_parser_config:
            model_id, model_factory = split_layout_recognize(pdf_parser_config)
            for obj in TenantLLMService.query(tenant_id=tenant_id, model_type="documentai", llm_name=model_id):
                obj = obj.to_dict()
                obj_api_key = ast.literal_eval(obj["api_key"])
                google_project_id = obj_api_key["google_project_id"]
                google_processor_id = obj_api_key["google_processor_id"]
                google_region = obj_api_key["google_region"]
                google_credentials_key = ["account", "client_id", "client_secret", "refresh_token", "type", "universe_domain"]
                google_credentials_info = {key: obj_api_key.get(key, "") for key in google_credentials_key}
                pdf_parser = Pdf_Custom(model_factory=model_factory, filename=filename, project_id=google_project_id, 
                                       procesor_id=google_processor_id, location=google_region, key=google_credentials_info)
                sections, tables = pdf_parser(filename if not binary else binary, from_page=from_page, 
                                            to_page=to_page, callback=callback)
        elif pdf_parser_config == "pdfplumber-OCR":
            pdf_parser = Pdf()
            sections, tables = pdf_parser(filename if not binary else binary, from_page=from_page, 
                                        to_page=to_page, callback=callback)
        elif pdf_parser_config == "PyPDF":
            pdf_parser = PlainParser()
            sections, tables = pdf_parser(filename if not binary else binary, from_page=from_page, 
                                        to_page=to_page, callback=callback)
        
        res = tokenize_table(tables, doc, is_english)

    elif re.search(r"\.(csv|xlsx?)$", filename, re.IGNORECASE):
        callback(0.1, "Start to parse Excel.")
        excel_parser = ExcelParser()
        if parser_config.get("html4excel"):
            sections = [(_, "") for _ in excel_parser.html(binary, 12) if _]
        else:
            sections = [(_, "") for _ in excel_parser(binary) if _]
        callback(0.8, "Finish parsing Excel.")

    elif re.search(r"\.(txt|py|js|java|c|cpp|h|php|go|ts|sh|cs|kt|sql)$", filename, re.IGNORECASE):
        callback(0.1, "Start to parse text file.")
        if binary:
            encoding = find_codec(binary)
            content = binary.decode(encoding, errors="ignore")
        else:
            with open(filename, "r", encoding='utf-8') as f:
                content = f.read()
        
        # Use LangChain text splitter
        chunks = text_splitter.split_text(content)
        sections = []
        for chunk in chunks:
            # Handle both string and Document objects
            if hasattr(chunk, 'page_content'):
                # Document object
                text = chunk.page_content
            else:
                # String object
                text = str(chunk)
            
            if text.strip():
                sections.append((text, ""))
        callback(0.8, "Finish parsing text file.")

    elif re.search(r"\.(md|markdown)$", filename, re.IGNORECASE):
        callback(0.1, "Start to parse Markdown.")
        if binary:
            encoding = find_codec(binary)
            content = binary.decode(encoding, errors="ignore")
        else:
            with open(filename, "r", encoding='utf-8') as f:
                content = f.read()
        
        # Use MarkdownHeaderTextSplitter
        chunks = text_splitter.split_text(content)
        sections = []
        for chunk in chunks:
            # Handle both string and Document objects
            if hasattr(chunk, 'page_content'):
                # Document object
                text = chunk.page_content
            else:
                # String object
                text = str(chunk)
            
            if text.strip():
                sections.append((text, ""))
        callback(0.8, "Finish parsing Markdown.")

    elif re.search(r"\.(htm|html)$", filename, re.IGNORECASE):
        callback(0.1, "Start to parse HTML.")
        if binary:
            encoding = find_codec(binary)
            content = binary.decode(encoding, errors="ignore")
        else:
            with open(filename, "r", encoding='utf-8') as f:
                content = f.read()
        
        # Use HTMLHeaderTextSplitter
        chunks = text_splitter.split_text(content)
        sections = []
        for chunk in chunks:
            # Handle both string and Document objects
            if hasattr(chunk, 'page_content'):
                # Document object
                text = chunk.page_content
            else:
                # String object
                text = str(chunk)
            
            if text.strip():
                sections.append((text, ""))
        callback(0.8, "Finish parsing HTML.")

    elif re.search(r"\.json$", filename, re.IGNORECASE):
        callback(0.1, "Start to parse JSON.")
        if binary:
            encoding = find_codec(binary)
            content = binary.decode(encoding, errors="ignore")
        else:
            with open(filename, "r", encoding='utf-8') as f:
                content = f.read()
        
        # Use TokenTextSplitter for JSON
        chunks = text_splitter.split_text(content)
        sections = []
        for chunk in chunks:
            # Handle both string and Document objects
            if hasattr(chunk, 'page_content'):
                # Document object
                text = chunk.page_content
            else:
                # String object
                text = str(chunk)
            
            if text.strip():
                sections.append((text, ""))
        callback(0.8, "Finish parsing JSON.")

    elif re.search(r"\.doc$", filename, re.IGNORECASE):
        callback(0.1, "Start to parse DOC.")
        binary = BytesIO(binary)
        doc_parsed = parser.from_buffer(binary)
        if doc_parsed.get('content', None) is not None:
            content = doc_parsed['content']
            
            # Use RecursiveCharacterTextSplitter for DOC
            chunks = text_splitter.split_text(content)
            sections = []
            for chunk in chunks:
                # Handle both string and Document objects
                if hasattr(chunk, 'page_content'):
                    # Document object
                    text = chunk.page_content
                else:
                    # String object
                    text = str(chunk)
                
                if text.strip():
                    sections.append((text, ""))
            
            callback(0.8, "Finish parsing DOC.")
        else:
            callback(0.8, f"tika.parser got empty content from {filename}.")
            logging.warning(f"tika.parser got empty content from {filename}.")
            return []

    else:
        raise NotImplementedError(
            "file type not supported yet(pdf, xlsx, doc, docx, txt, md, html, json supported)")

    st = timer()
    
    # For DOCX, use LangChain text splitter instead of naive_merge_docx
    if re.search(r"\.docx$", filename, re.IGNORECASE):
        if sections:
            # Combine all sections into one text
            combined_text = "\n".join([section[0] for section in sections if section[0].strip()])
            
            # Use LangChain text splitter
            chunks = text_splitter.split_text(combined_text)
            
            # Convert chunks to the format expected by tokenize_chunks
            chunk_texts = []
            for chunk in chunks:
                # Handle both string and Document objects
                if hasattr(chunk, 'page_content'):
                    # Document object
                    text = chunk.page_content
                else:
                    # String object
                    text = str(chunk)
                
                if text.strip():
                    chunk_texts.append(text)
            
            # Process chunks
            res.extend(tokenize_chunks(chunk_texts, doc, is_english, None))
        else:
            # Fallback to original naive_merge_docx if no sections
            chunks, images = naive_merge_docx(
                sections, chunk_size, delimiters)
            if kwargs.get("section_only", False):
                return chunks
            res.extend(tokenize_chunks_docx(chunks, doc, is_english, images))
    else:
        # For other file types, sections are already chunked by LangChain splitters
        if kwargs.get("section_only", False):
            return sections
        
        # Convert sections to the format expected by tokenize_chunks
        chunks = [section[0] for section in sections if section[0].strip()]
        res.extend(tokenize_chunks(chunks, doc, is_english, pdf_parser))
    
    logging.info("text_splitter_chunk({}): {}".format(filename, timer() - st))
    return res


def split_layout_recognize(layout_recognize):
    """
    Split the layout_recognize string into two parts: the part before and after the '@' character.
    Args:
    layout_recognize (str): Input string, e.g. 'prebuilt-layout@Azure AI Document Intelligence'

    Returns:
    tuple: (part before '@', part after '@') or (None, None) if there is no '@'
    """
    if not isinstance(layout_recognize, str) or '@' not in layout_recognize:
        return None, None
    
    parts = layout_recognize.split('@', 1)
    return parts[0].strip(), parts[1].strip()


if __name__ == "__main__":
    import sys

    def dummy(prog=None, msg=""):
        pass

    chunk(sys.argv[1], from_page=0, to_page=10, callback=dummy) 