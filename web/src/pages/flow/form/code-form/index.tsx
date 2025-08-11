import Editor, { loader } from '@monaco-editor/react';
import { Button, Form } from 'antd';
import { IOperatorForm } from '../../interface';
import { DynamicInputVariable } from './dynamic-input-variable';

import { ProgrammingLanguage } from '@/constants/agent';
import { ICodeForm } from '@/interfaces/database/flow';
import { SparklesIcon } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { AiCodeGenerationDialog } from './ai-code-generation-dialog';

loader.config({ paths: { vs: '/vs' } });

const CodeForm = ({ onValuesChange, form, node }: IOperatorForm) => {
  const { t } = useTranslation();
  const formData = node?.data.form as ICodeForm;
  const [aiDialogOpen, setAiDialogOpen] = useState(false);

  const handleCodeGenerated = (code: string) => {
    form?.setFieldsValue({ script: code });
    onValuesChange?.(
      { script: code },
      { ...form?.getFieldsValue(), script: code },
    );
  };

  // Get input variables from current form values instead of formData
  const [currentValues, setCurrentValues] = useState<any>(null);

  // Update currentValues when form changes
  const handleFormChange = (changedValues: any, allValues: any) => {
    setCurrentValues(allValues);
    onValuesChange?.(changedValues, allValues);
  };

  // Get input variables from current form values or formData
  const inputVariables = (
    currentValues?.arguments ||
    formData?.arguments ||
    []
  ).filter(
    (input: any): input is { name: string; component_id?: string } =>
      !!input?.name,
  );

  return (
    <Form
      name="basic"
      autoComplete="off"
      form={form}
      onValuesChange={handleFormChange}
      layout={'vertical'}
    >
      <DynamicInputVariable node={node}></DynamicInputVariable>

      <div className="flex justify-between items-center mb-2">
        <label className="text-sm font-medium">{t('flow.code')}</label>
        <Button
          type="default"
          size="small"
          onClick={() => setAiDialogOpen(true)}
          className="relative bg-white hover:bg-gray-50 border-2 border-transparent bg-gradient-to-r from-blue-500 via-purple-500 to-pink-500 bg-clip-border"
          style={{
            background:
              'linear-gradient(white, white) padding-box, linear-gradient(45deg, #3b82f6, #8b5cf6, #ec4899) border-box',
          }}
        >
          <div className="flex items-center gap-1">
            <SparklesIcon className="w-3 h-3 inline-block align-middle" />
            <span className="inline-block align-middle">
              {t('flow.generateWithAI')}
            </span>
          </div>
        </Button>
      </div>

      <Form.Item
        name={'script'}
        className="bg-gray-100 rounded dark:bg-gray-800"
      >
        <Editor
          height={600}
          theme="vs-dark"
          language="python"
          options={{
            minimap: { enabled: false },
            automaticLayout: true,
          }}
        />
      </Form.Item>

      {/* Hidden field to ensure lang is always set to python */}
      <Form.Item name={'lang'} hidden>
        <input type="hidden" value={ProgrammingLanguage.Python} />
      </Form.Item>

      <AiCodeGenerationDialog
        open={aiDialogOpen}
        onCancel={() => setAiDialogOpen(false)}
        onCodeGenerated={handleCodeGenerated}
        currentCode={form?.getFieldValue('script') || ''}
        inputVariables={inputVariables}
      />
    </Form>
  );
};

export default CodeForm;
