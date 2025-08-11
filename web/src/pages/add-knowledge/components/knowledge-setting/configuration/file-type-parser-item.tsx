import { useTranslate } from '@/hooks/common-hooks';
import { ParserOption, useAllFileTypeParsers } from '@/hooks/file-parser-hooks';
import { Form, Select } from 'antd';
import { memo, useEffect } from 'react';
import { useHasParsedDocument } from '../hooks';

/**
 * File type specific parsers component
 * Provides dropdowns for each file type parser
 */
const FileTypeParserItem = memo(function FileTypeParserItem() {
  const { t } = useTranslate('knowledgeConfiguration');
  const form = Form.useFormInstance();
  const disabled = useHasParsedDocument();

  // Get parsers for all file types
  const parserOptions = useAllFileTypeParsers();

  // Set default values when component mounts
  useEffect(() => {
    // Set default values for each parser if not already set
    Object.entries(parserOptions).forEach(([fileType, options]) => {
      if (
        options.length > 0 &&
        !form.getFieldValue(['parser_config', 'file_type_parsers', fileType])
      ) {
        form.setFieldValue(
          ['parser_config', 'file_type_parsers', fileType],
          options[0].value,
        );
      }
    });
  }, [form, parserOptions]);

  // Create dropdown for each file type
  const renderParserDropdown = (
    fileType: string,
    label: string,
    options: ParserOption[],
  ) => {
    if (options.length === 0) return null;

    const isStandardParser = (option: ParserOption) =>
      !option.value.includes('@');

    // Special handling for PDF parser
    if (fileType === 'pdf') {
      // Group options for better visualization
      const groups = [
        {
          label: 'Standard Parsers',
          options: options.filter(isStandardParser),
        },
      ];

      // Add OCR engine options
      const ocrOptions = options.filter((option) => !isStandardParser(option));
      if (ocrOptions.length > 0) {
        // Group by provider
        const providerGroups = new Map();
        ocrOptions.forEach((option) => {
          const provider = option.value.split('@')[1];
          if (!providerGroups.has(provider)) {
            providerGroups.set(provider, []);
          }
          providerGroups.get(provider).push(option);
        });

        providerGroups.forEach((options, provider) => {
          groups.push({
            label: provider,
            options,
          });
        });
      }

      return (
        <Form.Item
          name={['parser_config', 'file_type_parsers', fileType]}
          label={label}
          tooltip={t('fileTypeParserTip', { fileType })}
          rules={[{ required: true }]}
          key={fileType}
        >
          <Select
            placeholder={t('fileTypeParserPlaceholder', { fileType })}
            options={groups}
            disabled={disabled}
            popupMatchSelectWidth={false}
            listHeight={500}
          />
        </Form.Item>
      );
    }

    return (
      <Form.Item
        name={['parser_config', 'file_type_parsers', fileType]}
        label={label}
        tooltip={t('fileTypeParserTip', { fileType })}
        rules={[{ required: true }]}
        key={fileType}
      >
        <Select
          placeholder={t('fileTypeParserPlaceholder', { fileType })}
          options={options}
          disabled={disabled}
        />
      </Form.Item>
    );
  };

  return (
    <>
      {/* Document Parser Section Heading */}
      <div className="font-medium mb-4">{t('fileTypeParsers')}</div>

      {/* File Type Specific Parser Dropdowns */}
      {renderParserDropdown('docx', t('docxParser'), parserOptions.docx)}
      {renderParserDropdown('excel', t('excelParser'), parserOptions.excel)}
      {renderParserDropdown('ppt', t('pptParser'), parserOptions.ppt)}
      {renderParserDropdown('pdf', t('pdfParser'), parserOptions.pdf)}
      {renderParserDropdown('txt', t('txtParser'), parserOptions.txt)}
      {renderParserDropdown('md', t('mdParser'), parserOptions.md)}
      {renderParserDropdown('json', t('jsonParser'), parserOptions.json)}
      {renderParserDropdown('html', t('htmlParser'), parserOptions.html)}
    </>
  );
});

export default FileTypeParserItem;
