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
# Task service
from api.db.services.task_service import TaskService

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
                 to_page=100000, zoomin=3, callback=None, **kwargs):
        start = timer()
        first_start = start
        callback(0.2, msg="OCR started")
        self.__images__(
            filename if not binary else binary,
            zoomin,
            from_page,
            to_page,
            callback,
            doc_id=kwargs.get("doc_id")
        )
        def cancel_if_requested():
            doc_id = kwargs.get("doc_id")
            if doc_id and TaskService.do_cancel_by_docid(doc_id):
                if callback:
                    callback(-1, "Pdf __Call__  canceled by user.")
                print("Pdf __Call__ canceled by user.")
                raise Exception("Pdf __Call__  canceled by user.")

        callback(msg="OCR finished ({:.2f}s)".format(timer() - start))
        logging.info("OCR({}~{}): {:.2f}s".format(from_page, to_page, timer() - start))

        cancel_if_requested()
        start = timer()
        self._layouts_rec(zoomin)
        callback(0.35, "Layout analysis ({:.2f}s)".format(timer() - start))

        cancel_if_requested()
        start = timer()
        self._table_transformer_job(zoomin)
        callback(0.4, "Table analysis ({:.2f}s)".format(timer() - start))

        cancel_if_requested()
        start = timer()
        self._text_merge()
        callback(0.45, "Text merged ({:.2f}s)".format(timer() - start))
        tbls = self._extract_table_figure(True, zoomin, True, True)
        # self._naive_vertical_merge()
        self._concat_downward()
        # self._filter_forpages()

        logging.info("layouts cost: {}s".format(timer() - first_start))
        return [(b["text"], self._line_tag(b, zoomin))
                for b in self.boxes], tbls
        
class Pdf_Custom(BaseOCR):
    def __call__(self, filename, binary=None, from_page=0,
                 to_page=100000, zoomin=3, callback=None, **kwargs):
        start = timer()
        first_start = start
        callback(msg="OCR started")
        self.__images__(
            filename if not binary else binary,
            zoomin,
            from_page,
            to_page,
            callback,
            doc_id=kwargs.get("doc_id")
        )
        sections_all = []
        tables_all = []
        if self.model_factory == 'Azure AI Document Intelligence':
            sections_all, tables_all = self._ocr.get_result_all_document(self.page_images, self.filename, callback=callback, doc_id=kwargs.get("doc_id"))
        else:
            print('Run Google OCR!!!!!!!!!!!!!!!!!!')
            sections_all, tables_all = self._ocr.analyze_document(self.page_images, self.filename, callback=callback, doc_id=kwargs.get("doc_id"))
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



def chunk(filename, binary=None, from_page=0, to_page=100000,
          lang="Chinese", callback=None, **kwargs):
    
    """
        Supported file formats are docx, pdf, excel, txt.
        This method apply the naive ways to chunk files.
        Successive text will be sliced into pieces using 'delimiter'.
        Next, these successive pieces are merge into chunks whose token number is no more than 'Max token number'.
    """

    # Add command chunking table
    print("[chunk] Start chunking file:", filename)
    print("[chunk] Language:", lang)
    
    def cancel_if_requested():
        doc_id = kwargs.get("doc_id")
        if doc_id and TaskService.do_cancel_by_docid(doc_id):
            if callback:
                callback(-1, "Chunking canceled by user.")
            print("[chunk] Canceled by user.")
            raise Exception("Chunking canceled by user.")
    # Cancel if requested by user
    cancel_if_requested()

    is_english = lang.lower() == "english"  # is_english(cks)
    parser_config = kwargs.get(
        "parser_config", {
            "chunk_token_num": 128, "delimiter": "\n!?。；！？", "layout_recognize": "DeepDOC"})
    tenant_id = kwargs.get("tenant_id")
    doc = {
        "docnm_kwd": filename,
        "title_tks": rag_tokenizer.tokenize(re.sub(r"\.[a-zA-Z]+$", "", filename))
    }
    doc["title_sm_tks"] = rag_tokenizer.fine_grained_tokenize(doc["title_tks"])
    res = []
    pdf_parser = None

    const_start_parsing = 0.1  # Default start parsing percentage
    const_finish_parsing = 0.5  # Default finish parsing percentage

    if re.search(r"\.docx$", filename, re.IGNORECASE):
        callback(const_start_parsing, "Start to parse.")
        sections, tables = Docx()(filename, binary)
        res = tokenize_table(tables, doc, is_english)  # just for table

        callback(const_finish_parsing, "Finish parsing.")
        st = timer()

        chunks, images = naive_merge_docx(
            sections, int(parser_config.get(
                "chunk_token_num", 128)), parser_config.get(
                "delimiter", "\n!?。；！？"))

        if kwargs.get("section_only", False):
            return chunks

        res.extend(tokenize_chunks_docx(chunks, doc, is_english, images))
        logging.info("naive_merge({}): {}".format(filename, timer() - st))
        return res

    elif re.search(r"\.pdf$", filename, re.IGNORECASE):
        print('-'*70)
        print('Check flow dô đây là file naive.py')
        print('filename: ', filename)
        print('-'*70)
        pdf_parser_config = parser_config.get("file_type_parsers", {}).get("pdf", "pdfplumber-OCR")
        if "Azure AI Document Intelligence" in pdf_parser_config:
            callback(0.2, "Start to parse PDF with Azure AI parser.")
            model_id, model_factory = split_layout_recognize(pdf_parser_config)
            for obj in TenantLLMService.query(tenant_id=tenant_id, model_type="documentai", llm_name=model_id):
                obj = obj.to_dict()
                azure_api_key = obj["api_key"]
                azure_api_base = obj["api_base"]
                azure_model_id = model_id
                pdf_parser = Pdf_Custom(model_factory=model_factory, filename=filename,key=azure_api_key, model_id=azure_model_id, base_url=azure_api_base)
                sections, tables = pdf_parser(filename if not binary else binary, from_page=from_page, to_page=to_page, callback=callback, doc_id=kwargs.get("doc_id"))
        elif "google-vision-ocr" in pdf_parser_config:
            callback(0.2, "Start to parse PDF with Google Vision OCR parser.")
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
                                        procesor_id=google_processor_id, location=google_region, key=google_credentials_info,
                                        callback=callback, 
                                        doc_id=kwargs.get("doc_id"))
                sections, tables = pdf_parser(filename if not binary else binary, from_page=from_page, to_page=to_page, callback=callback)
                    
        elif pdf_parser_config == "pdfplumber-OCR":
            print("[chunk] Using pdfplumber-OCR")
            callback(0.2, "Start to parse PDF with pdfplumber-OCR.")
            pdf_parser = Pdf()
            sections, tables = pdf_parser(filename if not binary else binary, from_page=from_page, to_page=to_page,
                                        callback=callback, doc_id=kwargs.get("doc_id"))
            
        elif pdf_parser_config == "PyPDF":
            print("[chunk] Using PyPDF parser")
            callback(0.2, "Start to parse PDF with PyPDF.")
            pdf_parser = PlainParser() 
                        
            sections, tables = pdf_parser(filename if not binary else binary, from_page=from_page, to_page=to_page,
                                        callback=callback, doc_id=kwargs.get("doc_id"))
            

        # Debug for feature chunking table
        print('='*70)
        print('Debug: sections and tables result after parsing PDF:')
        for index, section in enumerate(sections):
            print(f"section {index}:\n {section}")
        for index, table in enumerate(tables):
            print(f"table {index}:\n {table}")
        print('='*70)

        print("==========Debug : PDF parser config:", parser_config)

        # Process tables with advanced chunking if requested AND using OCR parsers, otherwise use basic tokenization
        if (parser_config.get("enable_advanced_table_chunking", False) and 
            pdf_parser_config != "PyPDF"):
            print("==========Debug : Using advanced table chunking with table.py logic (OCR parser)")
            try:
                from rag.app.table import process_pdf_tables_with_advanced_chunking
                res = process_pdf_tables_with_advanced_chunking(
                    tables, 
                    doc, 
                    lang=lang, 
                    parser_config=parser_config,
                    kb_id=kwargs.get("kb_id"),
                    callback=callback
                )
                print(f"==========Debug : Advanced table chunking generated {len(res)} chunks")
                for index, chunk in enumerate(res):
                    if index<10:
                        print(f"========Debug advanced chunk {index}:\n", chunk)
            except Exception as e:
                print(f"==========Debug : Advanced table chunking failed: {str(e)}, falling back to basic tokenization")
                res = tokenize_table(tables, doc, is_english)
                print(f"==========Debug : Fallback basic tokenization generated {len(res)} chunks")
                for index, chunk in enumerate(res):
                    if index<10:
                        print(f"========Debug basic chunk {index}:\n", chunk)
        else:
            if parser_config.get("enable_advanced_table_chunking", False) and pdf_parser_config == "PyPDF":
                print("==========Debug : Advanced table chunking requested but PyPDF parser detected - using basic tokenization")
            else:
                print("==========Debug : Using basic table tokenization")
            res = tokenize_table(tables, doc, is_english)
            print(f"==========Debug : Basic table tokenization generated {len(res)} chunks")
            for index, chunk in enumerate(res):
                if index<10:
                    print(f"========Debug basic chunk {index}:\n", chunk)

    elif re.search(r"\.(csv|xlsx?)$", filename, re.IGNORECASE):
        # Add command chunking table
        print("[chunk] Start parsing Excel/csv")
        
        callback(const_start_parsing, "Start to parse.")
        excel_parser = ExcelParser()
        if parser_config.get("html4excel"):
            sections = [(_, "") for _ in excel_parser.html(binary, 12) if _]
        else:
            sections = [(_, "") for _ in excel_parser(binary) if _]

    elif re.search(r"\.(txt|py|js|java|c|cpp|h|php|go|ts|sh|cs|kt|sql)$", filename, re.IGNORECASE):
        callback(const_start_parsing, "Start to parse.")
        sections = TxtParser()(filename, binary,
                               parser_config.get("chunk_token_num", 128),
                               parser_config.get("delimiter", "\n!?;。；！？"))
        callback(const_finish_parsing, "Finish parsing.")

    elif re.search(r"\.(md|markdown)$", filename, re.IGNORECASE):
        callback(const_start_parsing, "Start to parse.")
        sections, tables = Markdown(int(parser_config.get("chunk_token_num", 128)))(filename, binary)
        res = tokenize_table(tables, doc, is_english)
        callback(const_finish_parsing, "Finish parsing.")

    elif re.search(r"\.(htm|html)$", filename, re.IGNORECASE):
        callback(const_start_parsing, "Start to parse.")
        sections = HtmlParser()(filename, binary)
        sections = [(_, "") for _ in sections if _]
        callback(const_finish_parsing, "Finish parsing.")

    elif re.search(r"\.json$", filename, re.IGNORECASE):
        callback(const_start_parsing, "Start to parse.")
        chunk_token_num = int(parser_config.get("chunk_token_num", 128))
        sections = JsonParser(chunk_token_num)(binary)
        sections = [(_, "") for _ in sections if _]
        callback(const_finish_parsing, "Finish parsing.")

    elif re.search(r"\.doc$", filename, re.IGNORECASE):
        callback(const_start_parsing, "Start to parse.")
        binary = BytesIO(binary)
        doc_parsed = parser.from_buffer(binary)
        if doc_parsed.get('content', None) is not None:
            sections = doc_parsed['content'].split('\n')
            sections = [(_, "") for _ in sections if _]
            callback(const_finish_parsing, "Finish parsing.")
        else:
            callback(const_finish_parsing, f"tika.parser got empty content from {filename}.")
            logging.warning(f"tika.parser got empty content from {filename}.")
            return []

    else:
        raise NotImplementedError(
            "file type not supported yet(pdf, xlsx, doc, docx, txt supported)")

    st = timer()
    chunks = naive_merge(
        sections, int(parser_config.get(
            "chunk_token_num", 128)), parser_config.get(
            "delimiter", "\n!?。；！？"))
    if kwargs.get("section_only", False):
        return chunks
    
    # print('-'*70)    
    # print('chunks: ', chunks)

    # res.extend(tokenize_chunks(chunks, doc, is_english, pdf_parser))

    # Use for loop here to check if users want to cancel the chunking process

    # Debug for feature chunking table
    print('='*70)
    print(f'Debug: show {len(chunks)} chunks:,\n{chunks}')
    print('='*70)
    for index, chunk in enumerate(chunks):
        # Add command chunking table
        if index%100 == 0:
            print(f"========Debug chunk {index} started========")
        cancel_if_requested()
        callback(const_finish_parsing + 0.3*(index+1)/len(chunks), msg="")#Update progress
        res.extend(tokenize_chunks([chunk], doc, is_english, pdf_parser))
        # Add command chunking table
        if index%100 == 0:
            print(f"========Debug chunk {index} finished.========")
    
    # print('res_final: ', res)
    # print('-'*70)    
    logging.info("naive_merge({}): {}".format(filename, timer() - st))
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
