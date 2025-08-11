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

import io, ast

import numpy as np
from PIL import Image

from api.db import LLMType
from api.db.services.llm_service import LLMBundle
from rag.nlp import tokenize
from deepdoc.vision import OCR

from rag.llm.documentai_model import AzureDocumentAI, GoogleDocumentAI
from api.db.services.llm_service import TenantLLMService
from api.utils.azure_doc_ai import DocumentGraph, analyze_pickle_file_path, image_to_base64


def chunk(filename, binary, tenant_id, lang, callback=None, **kwargs):
    img = Image.open(io.BytesIO(binary)).convert('RGB')
    doc = {
        "docnm_kwd": filename,
        "image": img
    }
    txt = ""
    parser_config = kwargs.get("parser_config", None)
    layout_recognize = parser_config.get("layout_recognize", "")
    
    if layout_recognize and 'Azure AI Document Intelligence' in layout_recognize:
        print('Using Azure AI Document Intelligence!!!')
        model_id, model_factory = split_layout_recognize(layout_recognize)        
        for obj in TenantLLMService.query(tenant_id=tenant_id, model_type="documentai", llm_name=model_id):
            obj = obj.to_dict()
            azure_api_key = obj["api_key"]
            azure_api_base = obj["api_base"]
            azure_model_id = model_id
            
            ocr = AzureDocumentAI(base_url=azure_api_base, key=azure_api_key, model_id=azure_model_id)
            res_graph = ocr.analyze_document(image_to_base64(img), filename, page=1)
            txt = ocr.graph_to_content(res_graph.graph)
    elif layout_recognize and 'google-vision-ocr' in layout_recognize:
        print('Using Google OCR with image!!!')
        model_id, model_factory = split_layout_recognize(layout_recognize)
        for obj in TenantLLMService.query(tenant_id=tenant_id, model_type="documentai", llm_name=model_id):
            obj = obj.to_dict()
            obj_api_key = ast.literal_eval(obj["api_key"])
            google_project_id = obj_api_key["google_project_id"]
            google_processor_id = obj_api_key["google_processor_id"]
            google_region = obj_api_key["google_region"]
            google_credentials_key = ["account", "client_id", "client_secret", "refresh_token", "type", "universe_domain"]
            google_credentials_info = {key: obj_api_key.get(key, "") for key in google_credentials_key}
            
            ocr = GoogleDocumentAI(project_id=google_project_id, location=google_region, processor_id=google_processor_id, key=google_credentials_info)
            txt = ocr.document_to_content(img)
    else:
        ocr = OCR()
        bxs = ocr(np.array(img))
        txt = "\n".join([t[0] for _, t in bxs if t[0]])
        
    eng = lang.lower() == "english"
    callback(0.4, "Finish OCR: (%s ...)" % txt[:12])
    if (eng and len(txt.split()) > 32) or len(txt) > 32:
        tokenize(doc, txt, eng)
        callback(0.8, "OCR results is too long to use CV LLM.")
        return [doc]

    try:
        callback(0.4, "Use CV LLM to describe the picture.")
        cv_mdl = LLMBundle(tenant_id, LLMType.IMAGE2TEXT, lang=lang)
        img_binary = io.BytesIO()
        img.save(img_binary, format='JPEG')
        img_binary.seek(0)
        ans = cv_mdl.describe(img_binary.read())
        callback(0.8, "CV LLM respond: %s ..." % ans[:32])
        txt += "\n" + ans
        tokenize(doc, txt, eng)
        return [doc]
    except Exception as e:
        callback(prog=-1, msg=str(e))

    return []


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