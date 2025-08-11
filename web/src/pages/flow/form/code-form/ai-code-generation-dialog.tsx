import { LlmModelType } from '@/constants/knowledge';
import { useSelectLlmOptionsByModelType } from '@/hooks/llm-hooks';
import {
  IGenerateCodeRequestBody,
  IGenerateCodeResponse,
} from '@/interfaces/request/llm';
import userService from '@/services/user-service';
import Editor from '@monaco-editor/react';
import { Button, Form, Input, Modal, Select, Tabs, message } from 'antd';
import {
  CodeIcon,
  CopyIcon,
  FileTextIcon,
  RotateCcwIcon,
  SparklesIcon,
} from 'lucide-react';
import { useCallback, useState } from 'react';
import { useTranslation } from 'react-i18next';

const { TextArea } = Input;
const { TabPane } = Tabs;

// Utility function to clean up markdown formatting from AI responses
const cleanCodeResponse = (content: string | undefined | null): string => {
  if (!content) {
    return '';
  }

  let cleanedCode = content.trim();

  // Remove markdown code blocks
  if (cleanedCode.includes('```python')) {
    cleanedCode = cleanedCode
      .replace(/```python\n?/g, '')
      .replace(/```\n?$/g, '');
  } else if (cleanedCode.includes('```')) {
    cleanedCode = cleanedCode.replace(/```\n?/g, '');
  }

  // Remove any leading/trailing explanatory text that might be left
  cleanedCode = cleanedCode.trim();

  return cleanedCode;
};

interface AiCodeGenerationDialogProps {
  open: boolean;
  onCancel: () => void;
  onCodeGenerated: (code: string) => void;
  currentCode?: string;
  inputVariables?: Array<{ name: string; component_id?: string }>;
}

interface GenerationForm {
  model_name: string;
  prompt: string;
}

export const AiCodeGenerationDialog = ({
  open,
  onCancel,
  onCodeGenerated,
  currentCode = '',
  inputVariables = [],
}: AiCodeGenerationDialogProps) => {
  const { t } = useTranslation();
  const [form] = Form.useForm<GenerationForm>();
  const [loading, setLoading] = useState(false);
  const [generatedCode, setGeneratedCode] = useState('');
  const [editableCode, setEditableCode] = useState('');
  const [activeTab, setActiveTab] = useState('prompt');
  const [conversationHistory, setConversationHistory] = useState<
    Array<{ role: 'user' | 'assistant'; content: string }>
  >([]);

  const allOptions = useSelectLlmOptionsByModelType();
  const chatModelOptions = allOptions[LlmModelType.Chat] || [];

  const handleGenerate = useCallback(async (values: GenerationForm) => {
    if (!values.model_name) {
      message.error(t('flow.selectModel'));
      return;
    }
    if (!values.prompt.trim()) {
      message.error(t('flow.enterPrompt'));
      return;
    }

    setLoading(true);
    try {
      // Build enhanced prompt with context
      let enhancedPrompt = values.prompt;

      if (inputVariables.length > 0) {
        const variableNames = inputVariables.map((v) => v.name).filter(Boolean);
        if (variableNames.length > 0) {
          enhancedPrompt += `\n\nNote: The function will receive these input parameters: ${variableNames.join(', ')}. Use these parameter names in your main function signature.`;
        }
      }

      if (currentCode && currentCode.trim()) {
        enhancedPrompt += `\n\nCurrent code template:\n\`\`\`python\n${currentCode}\n\`\`\`\n\nPlease replace this template with your implementation.`;
      }

      const requestBody: IGenerateCodeRequestBody = {
        model_name: values.model_name,
        prompt: enhancedPrompt,
        stream: false,
      };

      const response = await userService.generate_code(requestBody);

      if (response.data?.data) {
        const data = response.data.data as IGenerateCodeResponse;

        // Check if content exists
        if (!data.content) {
          message.error(t('flow.noCodeGenerated'));
          return;
        }

        // Check if content contains error
        if (data.content.includes('**ERROR**')) {
          message.error(
            `${t('flow.generationFailed')}: ${data.content.replace('**ERROR**: ', '')}`,
          );
          return;
        }

        // Clean up markdown formatting from the response
        const cleanedCode = cleanCodeResponse(data.content);

        if (!cleanedCode.trim()) {
          message.error(t('flow.emptyCodeGenerated'));
          return;
        }

        setGeneratedCode(cleanedCode);
        setEditableCode(cleanedCode);
        setActiveTab('result');

        // Add to conversation history
        setConversationHistory((prev) => [
          ...prev,
          { role: 'user', content: values.prompt },
          { role: 'assistant', content: data.content || '' },
        ]);

        message.success(t('flow.codeGeneratedSuccess'));
      } else {
        message.error(t('flow.noResponseReceived'));
      }
    } catch (error) {
      console.error('Error generating code:', error);
      message.error(t('flow.failedToGenerate'));
    } finally {
      setLoading(false);
    }
  }, []);

  const handleIterateOnCode = useCallback(
    async (values: GenerationForm) => {
      if (!values.model_name) {
        message.error(t('flow.selectModel'));
        return;
      }
      if (!values.prompt.trim()) {
        message.error(t('flow.enterPrompt'));
        return;
      }

      setLoading(true);
      try {
        const enhancedPrompt = `Based on this existing Python code:\n\n\`\`\`python\n${editableCode}\n\`\`\`\n\nPlease ${values.prompt}`;

        const requestBody: IGenerateCodeRequestBody = {
          model_name: values.model_name,
          prompt: enhancedPrompt,
          stream: false,
        };

        const response = await userService.generate_code(requestBody);

        if (response.data?.data) {
          const data = response.data.data as IGenerateCodeResponse;

          // Check if content exists
          if (!data.content) {
            message.error(t('flow.noCodeGenerated'));
            return;
          }

          // Check if content contains error
          if (data.content.includes('**ERROR**')) {
            message.error(
              `${t('flow.generationFailed')}: ${data.content.replace('**ERROR**: ', '')}`,
            );
            return;
          }

          // Clean up markdown formatting from the response
          const cleanedCode = cleanCodeResponse(data.content);

          if (!cleanedCode.trim()) {
            message.error(t('flow.emptyCodeGenerated'));
            return;
          }

          setGeneratedCode(cleanedCode);
          setEditableCode(cleanedCode);

          // Add to conversation history
          setConversationHistory((prev) => [
            ...prev,
            { role: 'user', content: values.prompt },
            { role: 'assistant', content: data.content || '' },
          ]);

          message.success(t('flow.codeUpdatedSuccess'));
        } else {
          message.error(t('flow.noResponseReceived'));
        }
      } catch (error) {
        console.error('Error iterating on code:', error);
        message.error(t('flow.failedToUpdate'));
      } finally {
        setLoading(false);
      }
    },
    [editableCode],
  );

  const handleApplyCode = () => {
    onCodeGenerated(editableCode);
    onCancel();
    message.success(t('flow.codeAppliedSuccess'));
  };

  const handleStartOver = () => {
    setGeneratedCode('');
    setEditableCode('');
    setConversationHistory([]);
    setActiveTab('prompt');
    form.resetFields();
  };

  const handleCopyCode = () => {
    navigator.clipboard.writeText(editableCode);
    message.success(t('flow.codeCopiedSuccess'));
  };

  const onFinish = (values: GenerationForm) => {
    if (activeTab === 'prompt') {
      handleGenerate(values);
    } else {
      handleIterateOnCode(values);
    }
  };

  return (
    <Modal
      title={
        <div className="flex items-center gap-2">
          <SparklesIcon className="w-5 h-5" />
          {t('flow.aiCodeGenerationTitle')}
        </div>
      }
      open={open}
      onCancel={onCancel}
      width={1000}
      footer={[
        <Button key="cancel" onClick={onCancel}>
          {t('flow.cancel')}
        </Button>,
        generatedCode && (
          <Button key="apply" type="primary" onClick={handleApplyCode}>
            {t('flow.applyCode')}
          </Button>
        ),
      ]}
    >
      <div className="mb-4 text-gray-600">
        {t('flow.aiCodeGenerationDescription')}
        {inputVariables.length > 0 && (
          <div className="mt-2 text-sm">
            <strong>{t('flow.inputVariablesLabel')}:</strong>{' '}
            {inputVariables.map((v) => v.name).join(', ')}
          </div>
        )}
      </div>

      <Tabs
        activeKey={activeTab}
        onChange={setActiveTab}
        items={[
          {
            key: 'prompt',
            label: (
              <span className="flex items-center gap-2">
                <CodeIcon className="w-4 h-4" />
                {t('flow.prompt')}
              </span>
            ),
            children: (
              <div className="space-y-4">
                <Form form={form} onFinish={onFinish} layout="vertical">
                  <Form.Item
                    label="Model"
                    name="model_name"
                    rules={[{ required: true, message: t('flow.selectModel') }]}
                  >
                    <Select
                      placeholder={t('flow.selectModel')}
                      options={chatModelOptions}
                      allowClear
                    />
                  </Form.Item>

                  <Form.Item
                    label={
                      generatedCode
                        ? t('flow.modifyCode')
                        : t('flow.describeCode')
                    }
                    name="prompt"
                    rules={[{ required: true, message: t('flow.enterPrompt') }]}
                  >
                    <TextArea
                      placeholder={
                        generatedCode
                          ? t('flow.promptPlaceholderModify')
                          : inputVariables.length > 0
                            ? `${t('flow.promptPlaceholderGenerate').replace('e.g., Create a function that reads a CSV file and calculates the average of a column...', `e.g., Process the input data (${inputVariables.map((v) => v.name).join(', ')}) and return the result...`)}`
                            : t('flow.promptPlaceholderGenerate')
                      }
                      rows={4}
                    />
                  </Form.Item>

                  <div className="flex gap-2">
                    <Button
                      type="primary"
                      htmlType="submit"
                      loading={loading}
                      className="flex items-center gap-1"
                    >
                      <SparklesIcon className="w-4 h-4 inline-block align-middle" />
                      <span className="inline-block align-middle">
                        {generatedCode
                          ? t('flow.updateCode')
                          : t('flow.generateCode')}
                      </span>
                    </Button>
                    {generatedCode && (
                      <Button
                        onClick={handleStartOver}
                        className="flex items-center gap-1"
                      >
                        <RotateCcwIcon className="w-4 h-4 inline-block align-middle" />
                        <span className="inline-block align-middle">
                          {t('flow.startOver')}
                        </span>
                      </Button>
                    )}
                  </div>
                </Form>

                {conversationHistory.length > 0 && (
                  <div className="mt-6">
                    <h4 className="font-medium mb-2">
                      {t('flow.conversationHistory')}
                    </h4>
                    <div className="space-y-2 max-h-40 overflow-y-auto">
                      {conversationHistory.map((msg, index) => (
                        <div
                          key={index}
                          className={`p-2 rounded text-sm ${
                            msg.role === 'user'
                              ? 'bg-blue-50 text-blue-800'
                              : 'bg-gray-50 text-gray-800'
                          }`}
                        >
                          <strong>
                            {msg.role === 'user' ? 'You:' : 'AI:'}
                          </strong>{' '}
                          {msg.role === 'user' ? msg.content : 'Generated code'}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ),
          },
          {
            key: 'result',
            label: (
              <span className="flex items-center gap-2">
                <FileTextIcon className="w-4 h-4" />
                {t('flow.codeResult')}
              </span>
            ),
            disabled: !generatedCode,
            children: (
              <div className="space-y-4">
                <div className="flex justify-between items-center">
                  <h4 className="font-medium">{t('flow.generatedCode')}</h4>
                  <Button
                    size="small"
                    onClick={handleCopyCode}
                    icon={<CopyIcon className="w-3 h-3" />}
                  >
                    {t('flow.copyCode')}
                  </Button>
                </div>

                <div className="border rounded">
                  <Editor
                    height={400}
                    defaultLanguage="python"
                    value={editableCode}
                    onChange={(value) => setEditableCode(value || '')}
                    theme="vs-dark"
                    options={{
                      minimap: { enabled: false },
                      automaticLayout: true,
                    }}
                  />
                </div>

                <Form form={form} onFinish={onFinish} layout="vertical">
                  <Form.Item
                    label={t('flow.furtherModifications')}
                    name="prompt"
                    rules={[{ required: true, message: t('flow.enterPrompt') }]}
                  >
                    <Input placeholder={t('flow.promptPlaceholderImprove')} />
                  </Form.Item>

                  <div className="flex gap-2">
                    <Button
                      htmlType="submit"
                      loading={loading}
                      className="flex items-center gap-1"
                    >
                      <SparklesIcon className="w-4 h-4 inline-block align-middle" />
                      <span className="inline-block align-middle">
                        {t('flow.improveCode')}
                      </span>
                    </Button>
                    <Button
                      onClick={handleStartOver}
                      className="flex items-center gap-1"
                    >
                      <RotateCcwIcon className="w-4 h-4 inline-block align-middle" />
                      <span className="inline-block align-middle">
                        {t('flow.startOver')}
                      </span>
                    </Button>
                  </div>
                </Form>
              </div>
            ),
          },
        ]}
      />
    </Modal>
  );
};
