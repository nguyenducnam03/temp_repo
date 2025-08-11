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
import re
import json
import time
import copy

from qdrant_client import QdrantClient
from qdrant_client.http import models
import numpy as np
import pandas as pd

from rag import settings
from rag.settings import TAG_FLD, PAGERANK_FLD
from rag.utils import singleton
from rag.utils.doc_store_conn import DocStoreConnection, MatchExpr, OrderByExpr, MatchTextExpr, MatchDenseExpr, \
    FusionExpr

ATTEMPT_TIME = 2

logger = logging.getLogger('ragflow.qdrant_conn')

@singleton
class QdrantConnection(DocStoreConnection):
    def __init__(self):
        self.info = {}
        # Get Qdrant configuration from settings
        qdrant_url = settings.QDRANT.get("url", "http://localhost:6333")
        qdrant_api_key = settings.QDRANT.get("api_key", None)
        
        # Ensure timeout is a number
        timeout = settings.QDRANT.get("timeout", 600)
        try:
            timeout = float(timeout)
        except (ValueError, TypeError):
            logger.warning(f"Invalid timeout value: {timeout}, using default 600")
            timeout = 600.0
        
        logger.info(f"Use Qdrant {qdrant_url} as the doc engine.")
        
        for i in range(ATTEMPT_TIME):
            try:
                # Initialize Qdrant client
                self.client = QdrantClient(
                    url=qdrant_url,
                    api_key=qdrant_api_key,
                    timeout=timeout
                )
                
                # Check connection
                collections = self.client.get_collections()
                
                self.info = {
                    "url": qdrant_url,
                    "collections": len(collections.collections),
                    "names": [c.name for c in collections.collections]
                }
                break
            except Exception as e:
                logger.warning(f"{str(e)}. Waiting Qdrant {qdrant_url} to be healthy.")
                time.sleep(5)
                
        if not hasattr(self, 'client') or self.client is None:
            msg = f"Qdrant {qdrant_url} is unhealthy in {ATTEMPT_TIME * 5}s."
            logger.error(msg)
            raise Exception(msg)
            
        logger.info(f"Qdrant {qdrant_url} is healthy.")

    """
    Database operations
    """

    def dbType(self) -> str:
        return "qdrant"

    def health(self) -> dict:
        """
        Return the health status of the database.
        """
        health_dict = {
            "type": "qdrant",
            "status": "green" if self.client else "red",
            "collections": self.info.get("collections", 0)
        }
        return health_dict

    """
    Table operations
    """

    def createIdx(self, indexName: str, knowledgebaseId: str, vectorSize: int):
        """
        Create a collection in Qdrant with given name and vector size
        """
        collection_name = f"{indexName}_{knowledgebaseId}"
        
        if self.indexExist(indexName, knowledgebaseId):
            return True
            
        try:
            vector_config = {
                f"q_{vectorSize}_vec": models.VectorParams(
                    size=vectorSize,
                    distance=models.Distance.COSINE,
                )
            }
            
            self.client.create_collection(
                collection_name=collection_name,
                vectors_config=vector_config,
                hnsw_config=models.HnswConfigDiff(
                    m=16,
                    ef_construct=200,
                    full_scan_threshold=10000,
                ),
                optimizers_config=models.OptimizersConfigDiff(
                    indexing_threshold=20000,
                    memmap_threshold=500000,
                ),
            )
            return True
        except Exception as e:
            error_msg = f"Error creating collection {collection_name}: {str(e)}"
            logger.exception(error_msg)
            return False

    def deleteIdx(self, indexName: str, knowledgebaseId: str):
        """
        Delete a collection in Qdrant
        """
        collection_name = f"{indexName}_{knowledgebaseId}"
        try:
            collections = self.client.get_collections().collections
            if collection_name in [c.name for c in collections]:
                self.client.delete_collection(collection_name=collection_name)
                logger.info(f"QDRANT dropped collection {collection_name}")
        except Exception as e:
            logger.exception(f"Error deleting collection {collection_name}: {str(e)}")

    def indexExist(self, indexName: str, knowledgebaseId: str) -> bool:
        """
        Check if a collection exists in Qdrant
        """
        collection_name = f"{indexName}_{knowledgebaseId}"
        try:
            collections = self.client.get_collections().collections
            exists = collection_name in [c.name for c in collections]
            return exists
        except Exception as e:
            logger.exception(f"Error checking existence of {collection_name}: {str(e)}")
            return False

    """
    Helper method for finding vector column name
    """
    def _find_vector_column(self, doc):
        """Find the vector column in a document"""
        for key in doc.keys():
            if re.match(r"q_\d+_vec", key):
                return key
        return None

    """
    CRUD operations
    """
    
    def field_keyword(self, field_name: str):
        is_keyword = field_name == "source_id" or (field_name.endswith("_kwd") and field_name != "docnm_kwd" and field_name != "knowledge_graph_kwd")
        return is_keyword

    def search(
            self, selectFields: list[str],
            highlightFields: list[str],
            condition: dict,
            matchExprs: list[MatchExpr],
            orderBy: OrderByExpr,
            offset: int,
            limit: int,
            indexNames: str | list[str],
            knowledgebaseIds: list[str],
            aggFields: list[str] = [],
            rank_feature: dict | None = None
    ):
        """
        Search with given parameters
        """
        if isinstance(indexNames, str):
            indexNames = indexNames.split(",")
        assert isinstance(indexNames, list) and len(indexNames) > 0, "indexNames must be a non-empty list"
        
        filter_condition = self._build_filter_from_condition(condition, knowledgebaseIds)
        
        vector_search = None
        vector_weight = 0.5
        vector_column_name = None
        for m in matchExprs:
            if isinstance(m, MatchDenseExpr):
                vector_search = m
                vector_column_name = m.vector_column_name
            elif isinstance(m, FusionExpr) and m.method == "weighted_sum" and "weights" in m.fusion_params:
                weights = m.fusion_params["weights"].split(",")
                if len(weights) >= 2:
                    try:
                        vector_weight = float(weights[1].strip())
                    except ValueError:
                        pass
        
        all_results = []
        total_hits = 0
        
        for indexName in indexNames:
            for knowledgebaseId in knowledgebaseIds:
                collection_name = f"{indexName}_{knowledgebaseId}"
                
                if not self.indexExist(indexName, knowledgebaseId):
                    continue
                
                try:
                    if vector_search and vector_search.embedding_data is not None:
                        vector_data = vector_search.embedding_data
                        if isinstance(vector_data, np.ndarray):
                            vector_data = vector_data.tolist()
                        
                        similarity = float(vector_search.extra_options.get("similarity", 0.0))
                        
                        search_results = self.client.search(
                            collection_name=collection_name,
                            query_vector=(vector_column_name, vector_data),
                            query_filter=filter_condition,
                            limit=limit,
                            offset=offset,
                            with_payload=True,
                            with_vectors=True,
                            score_threshold=similarity if similarity > 0 else 0
                        )
                        
                        for hit in search_results:
                            score = hit.score
                            payload = hit.payload
                            # Add vector to payload
                            if vector_column_name and vector_column_name in hit.vector:
                                payload[vector_column_name] = hit.vector[vector_column_name]
                            
                            if rank_feature and payload:
                                if PAGERANK_FLD in payload and PAGERANK_FLD in rank_feature:
                                    pagerank_boost = float(payload[PAGERANK_FLD]) * rank_feature[PAGERANK_FLD]
                                    score += pagerank_boost
                                if TAG_FLD in payload and isinstance(payload[TAG_FLD], dict):
                                    tag_data = payload[TAG_FLD]
                                    if isinstance(tag_data, str):
                                        try:
                                            tag_data = json.loads(tag_data)
                                        except:
                                            tag_data = {}
                                    for tag, tag_score in tag_data.items():
                                        if tag in rank_feature:
                                            tag_boost = float(tag_score) * rank_feature[tag]
                                            score += tag_boost
                            
                            all_results.append({
                                "_id": hit.id,
                                "_score": score * vector_weight,
                                "_source": payload
                            })
                        
                        total_hits += len(search_results)
                    else:
                        points = []
                        offset_id = None
                        while True:
                            current_batch, offset_id = self.client.scroll(
                                collection_name=collection_name,
                                scroll_filter=filter_condition,
                                limit=min(100, limit),
                                with_payload=True,
                                with_vectors=True,
                                offset=offset_id
                            )
                            points.extend(current_batch)
                            if not offset_id or len(points) >= limit:
                                break
                        
                        for point in points:
                            payload = point.payload
                            # Add vector to payload if needed
                            if vector_column_name and vector_column_name in point.vector:
                                payload[vector_column_name] = point.vector[vector_column_name]
                            all_results.append({
                                "_id": point.id,
                                "_score": 1.0,
                                "_source": payload
                            })
                        total_hits += len(points)
                
                except Exception as e:
                    error_msg = f"Search error in {collection_name}: {str(e)}"
                    logger.exception(error_msg)
        
        if orderBy and orderBy.fields:
            for field, order_type in reversed(orderBy.fields):
                reverse = (order_type != 0)
                def get_sort_key(x):
                    value = x["_source"].get(field, 0) if field in x["_source"] else 0
                    # Handle mixed data types for sorting
                    if isinstance(value, str):
                        # Try to convert string to appropriate numeric type
                        try:
                            if field.endswith('_int'):
                                return int(value)
                            elif field.endswith('_flt'):
                                return float(value)
                            else:
                                # For string fields, return as is for string comparison
                                return value
                        except (ValueError, TypeError):
                            # If conversion fails, return default numeric value
                            return 0
                    return value
                all_results.sort(key=get_sort_key, reverse=reverse)
        else:
            # Sort by score with type safety
            all_results.sort(key=lambda x: float(x["_score"]) if isinstance(x["_score"], (int, float, str)) and str(x["_score"]).replace('.', '').replace('-', '').isdigit() else 0.0, reverse=True)
        
        if offset > 0:
            all_results = all_results[offset:]
        if limit > 0:
            all_results = all_results[:limit]
        
        response = {
            "hits": {
                "total": {"value": total_hits, "relation": "eq"},
                "hits": all_results
            }
        }
        
        if aggFields:
            response["aggregations"] = self._compute_aggregations(all_results, aggFields)
        
        return response
    
    def _compute_aggregations(self, results, aggFields):
        """Helper method to compute aggregations from search results"""
        aggs = {}
        
        for field in aggFields:
            field_values = {}
            for hit in results:
                if field in hit["_source"]:
                    value = hit["_source"][field]
                    if isinstance(value, list):
                        for v in value:
                            field_values[v] = field_values.get(v, 0) + 1
                    elif isinstance(value, str) and "###" in value:
                        for v in value.split("###"):
                            if v:
                                field_values[v] = field_values.get(v, 0) + 1
                    else:
                        field_values[value] = field_values.get(value, 0) + 1
            aggs[f"aggs_{field}"] = {
                "buckets": [{"key": k, "doc_count": v} for k, v in field_values.items()]
            }
        
        return aggs
    
    def _normalize_id(self, id_value: str) -> str:
        """Normalize ID to UUID or unsigned integer."""
        if isinstance(id_value, str) and re.match(r'^[0-9a-fA-F]+$', id_value):
            padded_id = id_value.zfill(32)
            normalized_id = f"{padded_id[:8]}-{padded_id[8:12]}-{padded_id[12:16]}-{padded_id[16:20]}-{padded_id[20:]}"
            return normalized_id
        return id_value

    def _build_filter_from_condition(self, condition, knowledgebaseIds=None):
        """Build a Qdrant filter from condition dict"""
        must_conditions = []
        must_not_conditions = []
        if knowledgebaseIds:
            if len(knowledgebaseIds) == 1:
                must_conditions.append(
                    models.FieldCondition(
                        key="kb_id",
                        match=models.MatchValue(value=knowledgebaseIds[0])
                    )
                )
            elif len(knowledgebaseIds) > 1:
                must_conditions.append(
                    models.FieldCondition(
                        key="kb_id",
                        match=models.MatchAny(any=knowledgebaseIds)
                    )
                )
        
        if condition:
            for k, v in condition.items():
                if k == "kb_id" or not v:
                    continue
                if k == "exists":
                    must_conditions.append(
                        models.FieldCondition(
                            key=v,
                            match=models.IsNotEmptyCondition()
                        )
                    )
                elif k == "must_not":
                    if isinstance(v, dict):
                        for kk, vv in v.items():
                            if kk == "exists":
                                must_not_conditions.append(
                                    models.FieldCondition(
                                        key=vv,
                                        match=models.IsNotEmptyCondition()
                                    )
                                )
                elif isinstance(v, list):
                    must_conditions.append(
                        models.FieldCondition(
                            key=k,
                            match=models.MatchAny(any=v)
                        )
                    )
                else:
                    must_conditions.append(
                        models.FieldCondition(
                            key=k,
                            match=models.MatchValue(value=v)
                        )
                    )
        
        filter_result = models.Filter(must=must_conditions, must_not=must_not_conditions) if must_conditions or must_not_conditions else None
        return filter_result

    def get(self, chunkId: str, indexName: str, knowledgebaseIds: list[str]) -> dict | None:
        """
        Get a single document by ID
        """
        chunkId = self._normalize_id(chunkId)
        
        for knowledgebaseId in knowledgebaseIds:
            collection_name = f"{indexName}_{knowledgebaseId}"
            
            try:
                if not self.indexExist(indexName, knowledgebaseId):
                    continue
                
                points = self.client.retrieve(
                    collection_name=collection_name,
                    ids=[chunkId],
                    with_payload=True
                )
                
                if points and len(points) > 0:
                    chunk = points[0].payload or {}
                    chunk["id"] = chunkId
                    return chunk
            except Exception as e:
                logger.warning(f"Error retrieving {chunkId} from {collection_name}: {str(e)}")
        
        return None

    def insert(self, documents: list[dict], indexName: str, knowledgebaseId: str = None) -> list[str]:
        """
        Insert documents into Qdrant
        """
        collection_name = f"{indexName}_{knowledgebaseId}"
        try:
            points = []
            for doc in documents:
                assert "_id" not in doc, "_id should not be in document"
                assert "id" in doc, "id must be in document"
                
                doc_copy = copy.deepcopy(doc)
                point_id = self._normalize_id(doc_copy.pop("id"))
                
                vector_data = None
                vector_field = None
                for key in list(doc_copy.keys()):
                    if re.match(r"q_\d+_vec", key):
                        vector_field = key
                        vector_data = doc_copy.pop(key)
                        break
                
                if not vector_data:
                    logger.warning(f"No vector data found in document {point_id}")
                    continue
                
                if isinstance(vector_data, np.ndarray):
                    vector_data = vector_data.tolist()
                
                payload = {}
                for k, v in doc_copy.items():
                    if self.field_keyword(k):
                        if isinstance(v, list):
                            payload[k] = "###".join(v)
                        else:
                            payload[k] = v
                    elif re.search(r"_feas$", k):
                        payload[k] = json.dumps(v) if not isinstance(v, str) else v
                    elif k == 'kb_id':
                        if isinstance(v, list):
                            payload[k] = v[0]
                        else:
                            payload[k] = v
                    elif k == "position_int":
                        if isinstance(v, list):
                            arr = [num for row in v for num in row]
                            payload[k] = "_".join(f"{num:08x}" for num in arr)
                        else:
                            payload[k] = v
                    elif k in ["page_num_int", "top_int"]:
                        if isinstance(v, list):
                            payload[k] = "_".join(f"{num:08x}" for num in v)
                        else:
                            payload[k] = v
                    else:
                        payload[k] = v
                
                if 'available_int' not in payload:
                    payload['available_int'] = 1
                
                points.append(models.PointStruct(
                    id=point_id,
                    vector={vector_field: vector_data},
                    payload=payload
                ))
            
            if points:
                batch_size = 100
                for i in range(0, len(points), batch_size):
                    batch = points[i:i+batch_size]
                    self.client.upsert(
                        collection_name=collection_name,
                        points=batch
                    )
                
                logger.info(f"Inserted {len(points)} points into {collection_name}")
            
            return []
        except Exception as e:
            error_msg = f"Insert error: {str(e)}"
            logger.exception(error_msg)
            return [str(e)]

    def update(self, condition: dict, newValue: dict, indexName: str, knowledgebaseId: str) -> bool:
        """
        Update documents matching condition
        """
        collection_name = f"{indexName}_{knowledgebaseId}"
        try:
            payload = {}
            for k, v in newValue.items():
                if k == "remove":
                    continue
                if self.field_keyword(k):
                    if isinstance(v, list):
                        payload[k] = "###".join(v)
                    else:
                        payload[k] = v
                elif re.search(r"_feas$", k):
                    payload[k] = json.dumps(v)
                elif k == 'kb_id':
                    if isinstance(v, list):
                        payload[k] = v[0]
                    else:
                        payload[k] = v
                elif k == "position_int":
                    if isinstance(v, list):
                        arr = [num for row in v for num in row]
                        payload[k] = "_".join(f"{num:08x}" for num in arr)
                    else:
                        payload[k] = v
                elif k in ["page_num_int", "top_int"]:
                    if isinstance(v, list):
                        payload[k] = "_".join(f"{num:08x}" for num in v)
                    else:
                        payload[k] = v
                else:
                    payload[k] = v
            
            if "remove" in newValue:
                remove_value = newValue["remove"]
                if isinstance(remove_value, str) and remove_value == PAGERANK_FLD:
                    payload[remove_value] = 0
            
            if "id" in condition and isinstance(condition["id"], str):
                condition["id"] = self._normalize_id(condition["id"])
                self.client.set_payload(
                    collection_name=collection_name,
                    payload=payload,
                    points=[condition["id"]]
                )
            else:
                filter_must = []
                if knowledgebaseId:
                    filter_must.append(
                        models.FieldCondition(
                            key="kb_id",
                            match=models.MatchValue(value=knowledgebaseId)
                        )
                    )
                
                for k, v in condition.items():
                    if not v or k == "kb_id":
                        continue
                    if k == "exists":
                        filter_must.append(
                            models.FieldCondition(
                                key=v,
                                match=models.IsNotEmptyCondition()
                            )
                        )
                    elif isinstance(v, list):
                        filter_must.append(
                            models.FieldCondition(
                                key=k,
                                match=models.MatchAny(any=v)
                            )
                        )
                    else:
                        filter_must.append(
                            models.FieldCondition(
                                key=k,
                                match=models.MatchValue(value=v)
                            )
                        )
                
                filter_condition = models.Filter(must=filter_must)
                
                points = []
                offset_id = None
                while True:
                    batch, offset_id = self.client.scroll(
                        collection_name=collection_name,
                        scroll_filter=filter_condition,
                        limit=100,
                        with_payload=False
                    )
                    points.extend([p.id for p in batch])
                    if not offset_id or len(batch) < 100:
                        break
                
                if points:
                    batch_size = 100
                    for i in range(0, len(points), batch_size):
                        batch = points[i:i+batch_size]
                        self.client.set_payload(
                            collection_name=collection_name,
                            payload=payload,
                            points=batch
                        )
            
            logger.debug(f"Updated {collection_name}, filter {condition}, newValue {newValue}")
            return True
        except Exception as e:
            logger.exception(f"Update error: {str(e)}")
            return False

    def delete(self, condition: dict, indexName: str, knowledgebaseId: str) -> int:
        """
        Delete documents matching condition
        """
        collection_name = f"{indexName}_{knowledgebaseId}"
        try:
            if not self.indexExist(indexName, knowledgebaseId):
                logger.warning(f"Skipped deleting from {collection_name} - does not exist")
                return 0
            
            deleted_count = 0
            if "id" in condition:
                ids = condition["id"]
                if not isinstance(ids, list):
                    ids = [ids]
                ids = [self._normalize_id(id) for id in ids]
                if ids:
                    self.client.delete(
                        collection_name=collection_name,
                        points=ids
                    )
                    deleted_count = len(ids)
            else:
                filter_must = []
                if knowledgebaseId:
                    filter_must.append(
                        models.FieldCondition(
                            key="kb_id",
                            match=models.MatchValue(value=knowledgebaseId)
                        )
                    )
                
                for k, v in condition.items():
                    if not v or k == "kb_id":
                        continue
                    if k == "exists":
                        filter_must.append(
                            models.FieldCondition(
                                key=v,
                                match=models.IsNotEmptyCondition()
                            )
                        )
                    elif k == "must_not":
                        logger.warning(f"'must_not' condition not fully supported in Qdrant: {v}")
                        continue
                    elif isinstance(v, list):
                        filter_must.append(
                            models.FieldCondition(
                                key=k,
                                match=models.MatchAny(any=v)
                            )
                        )
                    else:
                        filter_must.append(
                            models.FieldCondition(
                                key=k,
                                match=models.MatchValue(value=v)
                            )
                        )
                
                if filter_must:
                    filter_condition = models.Filter(must=filter_must)
                    
                    count_before = self.client.count(
                        collection_name=collection_name,
                        count_filter=filter_condition
                    ).count
                    
                    self.client.delete(
                        collection_name=collection_name,
                        points_selector=models.FilterSelector(filter=filter_condition)
                    )
                    
                    count_after = self.client.count(
                        collection_name=collection_name,
                        count_filter=filter_condition
                    ).count
                    deleted_count = count_before - count_after
                else:
                    total_points = self.client.count(
                        collection_name=collection_name
                    ).count
                    
                    self.client.delete(
                        collection_name=collection_name,
                        points_selector=models.FilterSelector(filter=models.Filter(must=[]))
                    )
                    deleted_count = total_points
            
            logger.debug(f"Deleted from {collection_name}, filter {condition}, deleted {deleted_count} documents")
            return deleted_count
        except Exception as e:
            error_msg = f"Delete error: {str(e)}"
            logger.exception(error_msg)
            return 0

    """
    Helper functions for search result
    """

    def getTotal(self, res):
        if isinstance(res, tuple):
            total = res[1]
        else:
            total = res["hits"]["total"]["value"]
        return total

    def getChunkIds(self, res):
        if isinstance(res, tuple):
            res = res[0]
        ids = [hit["_id"] for hit in res["hits"]["hits"]]
        return ids

    def getFields(self, res, fields: list[str]) -> dict[str, dict]:
        if isinstance(res, tuple):
            res = res[0]
        
        res_fields = {}
        if not fields:
            return {}
        
        for hit in res["hits"]["hits"]:
            d = hit["_source"]
            m = {n: d.get(n) for n in fields if n in d}
            for n, v in list(m.items()):
                if self.field_keyword(n) and isinstance(v, str) and "###" in v:
                    m[n] = [kwd for kwd in v.split("###") if kwd]
                elif n == "position_int" and isinstance(v, str):
                    arr = [int(hex_val, 16) for hex_val in v.split('_') if hex_val]
                    m[n] = [arr[i:i+5] for i in range(0, len(arr), 5)]
                elif n in ["page_num_int", "top_int"] and isinstance(v, str):
                    m[n] = [int(hex_val, 16) for hex_val in v.split('_') if hex_val]
            
            m["id"] = hit["_id"]
            m["_score"] = hit["_score"]
            if m:
                res_fields[hit["_id"]] = m
        
        return res_fields

    def getHighlight(self, res, keywords: list[str], fieldnm: str):
        if isinstance(res, tuple):
            res = res[0]
        
        ans = {}
        for hit in res["hits"]["hits"]:
            id = hit["_id"]
            if fieldnm not in hit["_source"]:
                continue
                
            txt = hit["_source"][fieldnm]
            txt = re.sub(r"[\r\n]", " ", txt, flags=re.IGNORECASE | re.MULTILINE)
            txts = []
            for t in re.split(r"[.?!;\n]", txt):
                for w in keywords:
                    t = re.sub(
                        r"(^|[ .?/'\"\(\)!,:;-])(%s)([ .?/'\"\(\)!,:;-])" % re.escape(w),
                        r"\1<em>\2</em>\3",
                        t,
                        flags=re.IGNORECASE | re.MULTILINE
                    )
                if re.search(r"<em>[^<>]+</em>", t, flags=re.IGNORECASE | re.MULTILINE):
                    txts.append(t)
            
            # If highlights found, return them joined, otherwise return original content
            if txts:
                ans[id] = "...".join(txts)
            else:
                ans[id] = txt[:200] + "..." if len(txt) > 200 else txt
        
        return ans
    def getAggregation(self, res, fieldnm: str):
        if isinstance(res, tuple):
            res = res[0]
        
        if "aggregations" in res and f"aggs_{fieldnm}" in res["aggregations"]:
            buckets = res["aggregations"][f"aggs_{fieldnm}"]["buckets"]
            result = [(b["key"], b["doc_count"]) for b in buckets]
            return result
        
        field_values = {}
        for hit in res["hits"]["hits"]:
            if fieldnm in hit["_source"]:
                value = hit["_source"][fieldnm]
                if isinstance(value, list):
                    for v in value:
                        field_values[v] = field_values.get(v, 0) + 1
                elif isinstance(value, str) and "###" in value:
                    for v in value.split("###"):
                        if v:
                            field_values[v] = field_values.get(v, 0) + 1
                else:
                    field_values[value] = field_values.get(value, 0) + 1
        
        result = [(k, v) for k, v in field_values.items()]
        return result
    
    """
    SQL
    """

    def sql(self, sql: str, fetch_size: int, format: str):
        """
        SQL support (Not implemented for Qdrant)
        """
        logger.warning("SQL operations are not supported in Qdrant connector")
        return None
