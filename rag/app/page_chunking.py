#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PageChunking: Splits PDF documents by pages
Supports OCR engine selection for text extraction
"""

import logging
import io
import traceback
from typing import List, Dict, Any, Optional
from copy import deepcopy

try:
    from deepdoc.parser import PdfParser, PlainParser
    from rag.nlp import rag_tokenizer
    from api.db.services.llm_service import TenantLLMService 
    from rag.llm.chat_model import Base as LLMBundle
    from api.db import LLMType
    from deepdoc.vision import OCR
    from deepdoc.vision.layout_recognizer import LayoutRecognizer
    from rag.llm.documentai_model import AzureDocumentAI
    from api.utils.azure_doc_ai import image_to_base64
    from pypdf import PdfReader as pdf2_read
    from pdf2image import convert_from_path, convert_from_bytes
    from io import BytesIO
    import ast
except ImportError as e:
    logging.error(f"Import error in page_chunking: {e}")

class Pdf:
    def __call__(self, filename, binary=None, from_page=0, to_page=100000, **kwargs):
        """
        Extract content page by page using pypdf
        """
        try:
            self.total_page = 0
            from_page = int(from_page)
            to_page = int(to_page)
            
            # Open PDF document
            if binary:
                pdf_reader = pdf2_read(BytesIO(binary))
            else:
                pdf_reader = pdf2_read(filename)
            
            pages = []
            total_pages = min(len(pdf_reader.pages), to_page)
            
            # Extract text from each page
            for page_num in range(from_page, total_pages):
                try:
                    page = pdf_reader.pages[page_num]
                    page_text = page.extract_text()
                    
                    if page_text.strip():  # Only add non-empty pages
                        pages.append({
                            "content_with_weight": page_text.strip(),
                            "page_num": page_num + 1
                        })
                        
                except Exception as e:
                    logging.warning(f"Failed to extract text from page {page_num + 1}: {e}")
                    continue
            
            self.total_page = len(pages)
            logging.info(f"PDF parsing successful: {self.total_page} pages extracted from {total_pages - from_page} total pages")
            
            return pages
            
        except Exception as e:
            logging.error(f"PDF parsing failed: {e}")
            traceback.print_exc()
            return []


def chunk(filename, binary=None, from_page=0, to_page=100000,
                 lang="Chinese", callback=None, **kwargs):
    """
    Page-based chunking for PDF files
    Each page becomes a separate chunk
    Supports OCR engine selection via layout_recognize parameter
    """
    
    logging.info("="*80)
    logging.info("PAGE CHUNKING STARTED")
    logging.info("="*80)
    logging.info(f"Processing file: {filename}")
    logging.info(f"File format: PDF")
    logging.info(f"Page range: {from_page} to {to_page}")
    logging.info(f"Method: PageChunking (Page-by-page splitting)")
    logging.info(f"No text splitters or delimiters used")
    
    res = []
    parser_config = kwargs.get("parser_config", {})
    tenant_id = kwargs.get("tenant_id", "")
    
    # OCR Engine selection
    layout_recognize = parser_config.get("layout_recognize", "")
    use_ocr = bool(layout_recognize)
    
    if layout_recognize:
        logging.info(f"OCR Engine: {layout_recognize}")
        if 'Azure AI Document Intelligence' in layout_recognize:
            logging.info(f"Using Azure AI Document Intelligence")
        elif 'google-vision-ocr' in layout_recognize:
            logging.info(f"Using Google Vision OCR")
        else:
            logging.info(f"Using DeepDoc OCR")
    else:
        logging.info(f"OCR Engine: Default PDF Parser (no OCR)")
    logging.info("="*80)
    
    try:
        # Initialize PDF parser
        pdf_parser = Pdf()
        
        if use_ocr:
            # Use OCR-based extraction
            # Remove tenant_id from kwargs to avoid duplicate argument
            ocr_kwargs = {k: v for k, v in kwargs.items() if k != 'tenant_id'}
            page_chunks = extract_with_ocr(filename, binary, from_page, to_page, 
                                         layout_recognize, tenant_id, lang, callback, **ocr_kwargs)
        else:
            # Use default PDF parser
            page_chunks = pdf_parser(filename, binary, from_page, to_page, **kwargs)
            if callback:
                callback(0.5, f"Extracted {len(page_chunks)} pages using PDF parser")
                
        logging.info(f"Processing {len(page_chunks)} pages as separate chunks...")
        
        # Convert each page to a chunk
        for page_num, page_content in enumerate(page_chunks, start=from_page):
            if not page_content:
                continue
                
            chunk_doc = {
                "docnm_kwd": filename,
                "title_tks": rag_tokenizer.tokenize(f"Page {page_num}"),
                "page_num_int": [page_num],
            }
            
            # Handle different page content formats
            if isinstance(page_content, dict):
                # Already structured content
                text_content = page_content.get("content_with_weight", "")
                chunk_doc.update(page_content)
            elif isinstance(page_content, str):
                # Plain text content
                text_content = page_content
                chunk_doc["content_with_weight"] = text_content
            else:
                # Convert to string
                text_content = str(page_content)
                chunk_doc["content_with_weight"] = text_content
            
            # Tokenize content
            if text_content.strip():
                chunk_doc["content_ltks"] = rag_tokenizer.tokenize(text_content)
                chunk_doc["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(text_content)
                
                # Token count
                chunk_doc["token_num"] = len(chunk_doc["content_ltks"])
                
                res.append(chunk_doc)
                logging.info(f"Page {page_num} processed -> Chunk {len(res)} created (tokens: {chunk_doc.get('token_num', 0)})")
            else:
                logging.warning(f"Page {page_num} has no content, skipping")
                
        if callback:
            callback(1.0, f"PageChunking completed: {len(res)} chunks created")
            
    except Exception as e:
        error_msg = f"PageChunking failed: {e}"
        logging.error(error_msg)
        traceback.print_exc()
        if callback:
            callback(prog=-1, msg=error_msg)
        return []
    
    logging.info("="*80)
    logging.info("PAGE CHUNKING COMPLETED")
    logging.info("="*80)
    logging.info(f"Total chunks generated: {len(res)}")
    if res:
        avg_tokens = sum(chunk.get('token_num', 0) for chunk in res) / len(res)
        logging.info(f"Average tokens per chunk: {avg_tokens:.1f}")
    logging.info(f"Processing method: Page-by-page splitting")
    logging.info(f"OCR Engine: {'Used' if use_ocr else 'Not used'}")
    logging.info(f"File: {filename}")
    logging.info("="*80)
    
    return res


def extract_with_ocr(filename, binary, from_page, to_page, layout_recognize, 
                    tenant_id, lang, callback, **kwargs):
    """
    Extract page content using OCR
    """
    logging.info(f"Starting OCR extraction with engine: {layout_recognize}")
    
    try:
        # Convert PDF to images for OCR - with fallback mechanism
        from PIL import Image
        
        images = []
        
        # Try pdf2image first (requires poppler)
        try:
            if binary:
                # For binary data, convert specific page range
                images = convert_from_bytes(
                    binary, 
                    first_page=from_page + 1,  # pdf2image uses 1-based indexing
                    last_page=min(to_page, 100),  # Reasonable limit
                    dpi=200  # Good quality for OCR
                )
            else:
                # For file path
                images = convert_from_path(
                    filename,
                    first_page=from_page + 1,  # pdf2image uses 1-based indexing  
                    last_page=min(to_page, 100),  # Reasonable limit
                    dpi=200  # Good quality for OCR
                )
            logging.info(f"PDF to images conversion successful using pdf2image")
            
        except Exception as pdf2image_error:
            logging.warning(f"pdf2image failed (poppler not available): {pdf2image_error}")
            logging.info("Falling back to pdfplumber for image extraction...")
            
            # Fallback: Use pdfplumber to extract images
            try:
                import pdfplumber
                
                if binary:
                    pdf = pdfplumber.open(BytesIO(binary))
                else:
                    pdf = pdfplumber.open(filename)
                
                # Extract pages as images using pdfplumber
                for page_num in range(from_page, min(len(pdf.pages), to_page)):
                    try:
                        page = pdf.pages[page_num]
                        # Convert page to image with pdfplumber
                        img = page.to_image(resolution=200)
                        images.append(img.original)  # Get PIL Image
                        
                    except Exception as page_error:
                        logging.warning(f"Failed to convert page {page_num + 1} to image: {page_error}")
                        continue
                
                pdf.close()
                logging.info(f"PDF to images conversion successful using pdfplumber fallback")
                
            except Exception as pdfplumber_error:
                logging.error(f"Pdfplumber fallback also failed: {pdfplumber_error}")
                # Final fallback: Extract text without images
                logging.info("Final fallback: Extract text without OCR...")
                return extract_text_without_ocr(filename, binary, from_page, to_page)
            
        pages_content = []
        
        for page_idx, img in enumerate(images):
            try:
                page_num = from_page + page_idx
                
                # Extract text using OCR
                if 'Azure AI Document Intelligence' in layout_recognize:
                    text_content = extract_with_azure_ocr(img, layout_recognize, tenant_id)
                elif 'google-vision-ocr' in layout_recognize:
                    text_content = extract_with_google_ocr(img, layout_recognize, tenant_id)
                else:
                    text_content = extract_with_deepdoc_ocr(img)
                
                if text_content.strip():
                    # Convert PIL Image to bytes for storage if needed
                    img_buffer = io.BytesIO()
                    img.save(img_buffer, format='PNG')
                    img_data = img_buffer.getvalue()
                    
                    page_content = {
                        "content_with_weight": text_content,
                        "page_num": page_num + 1,
                        "image": img_data  # Store image data if needed
                    }
                    pages_content.append(page_content)
                    
                if callback:
                    progress = (page_idx + 1) / len(images)
                    callback(progress * 0.8, f"OCR processing page {page_num + 1}")
                    
            except Exception as e:
                logging.error(f"Failed to process page {page_num + 1}: {e}")
                continue
                
        logging.info(f"OCR extraction completed: {len(pages_content)} pages processed")
        return pages_content
        
    except Exception as e:
        logging.error(f"OCR extraction failed: {e}")
        traceback.print_exc()
        return []


def extract_with_azure_ocr(img, layout_recognize, tenant_id):
    """
    Extract text using Azure AI Document Intelligence
    """
    try:
        # Parse layout_recognize for model info
        model_id, model_factory = split_layout_recognize(layout_recognize)
        
        # Get Azure credentials from tenant config
        for obj in TenantLLMService.query(tenant_id=tenant_id, model_type="documentai", llm_name=model_id):
            obj = obj.to_dict()
            azure_api_key = obj["api_key"]
            azure_api_base = obj["api_base"] 
            azure_model_id = model_id
            
            ocr = AzureDocumentAI(
                base_url=azure_api_base,
                key=azure_api_key, 
                model_id=azure_model_id
            )
            
            # Convert image to base64 bytes for Azure API
            img_bytes = image_to_base64(img)
            
            # Analyze document and get result
            result_graph = ocr.analyze_document(img_bytes, f"page_chunk.pdf", page=1)
            text_content = ocr.graph_to_content(result_graph.graph)
            
            return text_content
            
    except Exception as e:
        logging.error(f"Azure AI Document Intelligence failed: {e}")
        # Fallback to DeepDoc OCR
        return extract_with_deepdoc_ocr(img)
    
    return ""


def extract_with_google_ocr(img, layout_recognize, tenant_id):
    """
    Extract text using Google Vision OCR
    """
    try:
        from deepdoc.vision.google_doc_ai import GoogleDocumentAI
        
        # Parse layout_recognize for model info
        model_id, model_factory = split_layout_recognize(layout_recognize)
        
        # Get Google credentials from tenant config
        for obj in TenantLLMService.query(tenant_id=tenant_id, model_type="documentai", llm_name=model_id):
            obj = obj.to_dict()
            obj_api_key = ast.literal_eval(obj["api_key"])
            google_project_id = obj_api_key["google_project_id"]
            google_processor_id = obj_api_key["google_processor_id"] 
            google_region = obj_api_key["google_region"]
            google_credentials_key = ["account", "client_id", "client_secret", "refresh_token", "type", "universe_domain"]
            google_credentials_info = {key: obj_api_key.get(key, "") for key in google_credentials_key}
            
            ocr = GoogleDocumentAI(
                project_id=google_project_id, 
                location=google_region,
                processor_id=google_processor_id, 
                key=google_credentials_info
            )
            return ocr.document_to_content(img)
            
    except Exception as e:
        logging.error(f"Google OCR failed: {e}")
        # Fallback to DeepDoc OCR
        return extract_with_deepdoc_ocr(img)
    
    return ""


def extract_with_deepdoc_ocr(img):
    """
    Extract text using DeepDoc OCR
    """
    try:
        import numpy as np
        
        ocr = OCR()
        bxs = ocr(np.array(img))
        text_content = "\n".join([t[0] for _, t in bxs if t[0]])
        return text_content
        
    except Exception as e:
        logging.error(f"DeepDoc OCR failed: {e}")
        return ""


def extract_text_without_ocr(filename, binary, from_page, to_page):
    """
    Final fallback: Extract text without OCR using pypdf
    """
    try:
        logging.info("Extracting text without OCR using pypdf...")
        
        # Use our existing Pdf class
        pdf_parser = Pdf()
        pages = pdf_parser(filename, binary, from_page, to_page)
        
        logging.info(f"Text extraction without OCR successful: {len(pages)} pages")
        return pages
        
    except Exception as e:
        logging.error(f"Text extraction without OCR failed: {e}")
        return []


def split_layout_recognize(layout_recognize):
    """
    Split layout_recognize string to get model_id and factory
    Format: "model_id@factory" or just "model_id"
    """
    if '@' in layout_recognize:
        model_id, model_factory = layout_recognize.split('@', 1)
    else:
        model_id = layout_recognize
        model_factory = "unknown"
    
    return model_id, model_factory