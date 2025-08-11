import { LlmModelType } from '@/constants/knowledge';
import { useSelectLlmOptionsByModelType } from '@/hooks/llm-hooks';
import type { ReactNode } from 'react';
import { useMemo } from 'react';

/**
 * Option type for file parsers
 * Compatible with Ant Design's Select component options
 */
export type ParserOption = {
  label: string | ReactNode;
  value: string;
  /** Optional metadata about the model (for Document AI options) */
  rawModelInfo?: {
    modelName: string;
    provider: string;
  };
};

/**
 * Gets parser options for a specific file type
 * @param fileType The file type to get parsers for
 * @returns An array of parser options
 */
export const useFileTypeParserOptions = (fileType: string): ParserOption[] => {
  // Get OCR options to dynamically include in PDF parsers
  const ocrOptions = useDocumentAiParserOptions();

  return useMemo(() => {
    switch (fileType.toLowerCase()) {
      case 'docx':
        return [{ label: 'python-docx', value: 'python-docx' }];
      case 'excel':
        return [{ label: 'pandas-openpyxl', value: 'pandas-openpyxl' }];
      case 'ppt':
        return [{ label: 'python-pptx', value: 'python-pptx' }];
      case 'pdf':
        const standardOptions = [
          { label: 'pdfplumber-OCR', value: 'pdfplumber-OCR' },
          { label: 'PyPDF', value: 'PyPDF' },
        ];

        // Combine standard options with OCR options
        return [...standardOptions, ...ocrOptions];
      case 'txt':
        return [{ label: 'text-parser', value: 'text-parser' }];
      case 'md':
        return [{ label: 'markdown-parser', value: 'markdown-parser' }];
      case 'json':
        return [{ label: 'json-parser', value: 'json-parser' }];
      case 'html':
        return [{ label: 'html_text', value: 'html_text' }];
      default:
        return [];
    }
  }, [fileType, ocrOptions]);
};

/**
 * Returns all available file types and their parsers
 * @returns An object with file types as keys and arrays of parser options as values
 */
export const useAllFileTypeParsers = (): Record<string, ParserOption[]> => {
  // Get OCR options to dynamically include in PDF parsers
  const ocrOptions = useDocumentAiParserOptions();

  return useMemo(() => {
    const standardPdfOptions = [{ label: 'PyPDF', value: 'PyPDF' }];

    // Combine standard options with OCR options for PDF
    const pdfOptions = [...standardPdfOptions, ...ocrOptions];

    return {
      docx: [{ label: 'python-docx', value: 'python-docx' }],
      excel: [{ label: 'pandas-openpyxl', value: 'pandas-openpyxl' }],
      ppt: [{ label: 'python-pptx', value: 'python-pptx' }],
      pdf: pdfOptions,
      txt: [{ label: 'text-parser', value: 'text-parser' }],
      md: [{ label: 'markdown-parser', value: 'markdown-parser' }],
      json: [{ label: 'json-parser', value: 'json-parser' }],
      html: [{ label: 'html_text', value: 'html_text' }],
    };
  }, [ocrOptions]);
};

/**
 * Returns dynamically available Document AI options to use as PDF parsers
 * @returns An array of Document AI options formatted for PDF parsing
 */
export const useDocumentAiParserOptions = (): ParserOption[] => {
  const allOptions = useSelectLlmOptionsByModelType();

  return useMemo(() => {
    const options: ParserOption[] = [];

    const documentAiOptions = allOptions[LlmModelType.DocummentAI] || [];

    // Map each DocumentAI option group to PDF parser option
    documentAiOptions.forEach((group) => {
      if (group.options && group.options.length > 0) {
        // For each model in the group, create a PDF parser option
        group.options.forEach((model) => {
          const value = `${model.value}`;

          options.push({
            label: model.label, // This already contains the icon from OCR engine options
            value: value,
            rawModelInfo: {
              modelName: model.value,
              provider: group.label,
            },
          });
        });
      }
    });

    return options;
  }, [allOptions]);
};
