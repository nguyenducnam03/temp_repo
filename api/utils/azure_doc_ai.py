import networkx as nx
from typing import Dict, Any, List
import json
import os
import re
import io
import base64
from PIL import Image

class DocumentGraph:
    def __init__(self):
        self.graph = nx.DiGraph()

    @staticmethod
    def generate_node_id(file_name: str, page: int, element_type: str, element_index: int) -> str:
        """
        Generate a unique node ID using file and element information
        Args:
            file_name: name of the document file
            page: page number
            element_type: type of element (section/table/paragraph/figure)
            element_index: index of the element
        Returns:
            str: unique node ID
        """
        # Remove file extension and special characters
        clean_filename = file_name.split('.')[0].replace(' ', '_').replace('-', '_')
        
        # Create node ID
        node_id = f"{clean_filename}_p{page}_{element_type}_{element_index}"
        
        return node_id

    def has_node(self, node_id: str) -> bool:
        """Check if a node exists in the graph"""
        return self.graph.has_node(node_id)

    def add_node_with_attrs(self, node_id: str, node_type: str, node_level: str, attrs: Dict[str, Any]):
        """Add a node with its attributes to the graph"""
        self.graph.add_node(node_id,  node_type=node_type, node_level=node_level, **attrs)

    def add_edge_with_type(self, source: str, target: str, edge_attrs: Dict[str, Any]):
        """Add an edge with type information"""
        self.graph.add_edge(source, target, **edge_attrs)


def get_clean_filename(file_path: str) -> str:
    """
    Extract and clean filename from file path
    Args:
        file_path: Full path to file (e.g., 'path/to/my-file.pdf')
    Returns:
        str: Clean filename without extension (e.g., 'my_file')
    """
    filename = os.path.basename(file_path)
    filename_no_ext = os.path.splitext(filename)[0]
    return filename_no_ext


def analyze_pickle_file_path(path: str) -> tuple[str, str, int]:
    try:
        filename = None
        page_no = None
        path_parts = path.replace('/', '\\').split('\\')[-1]
        base_name, ext = os.path.splitext(path_parts)

        matches = re.findall(r'_page_(\d+)', base_name)
        if matches:
            page_no = int(matches[-1])
            filename = base_name.split(f"_page_{matches[0]}")[0]
        else:
            filename = base_name
            page_no = 1

        clean_filename = get_clean_filename(path)
    except Exception as e:
        raise Exception(f"{path} not match /pdf_filename/[filename]_page_[page_no]_resize.jpg.pkl. Error: {e}")
    
    return clean_filename, filename, page_no


def image_to_base64(image: Image.Image) -> str:
    """
    Convert a PIL Image to a base64 encoded string.
    
    Args:
        image (PIL.Image.Image): The input PIL Image object
        
    Returns:
        str: Base64 encoded string of the image
    """
    # Create a bytes buffer
    buffer = io.BytesIO()
    
    # Save image to buffer in PNG format (or change to JPEG, etc. if needed)
    image.save(buffer, format="PNG")
    
    # Get the bytes from buffer
    image_bytes = buffer.getvalue()
    
    # Encode bytes to base64 string
    base64_string = base64.b64encode(image_bytes).decode('utf-8')
    
    return base64_string