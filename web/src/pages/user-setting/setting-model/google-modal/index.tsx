import { useTranslate } from '@/hooks/common-hooks';
import { IModalProps } from '@/interfaces/common';
import { IAddLlmRequestBody } from '@/interfaces/request/llm';
import { UploadOutlined } from '@ant-design/icons';
import {
  Button,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Upload,
  message,
} from 'antd';
import { useEffect, useState } from 'react';

type FieldType = IAddLlmRequestBody & {
  google_project_id: string;
  google_region: string;
  google_processor_id: string;
  google_service_account_key?: string;
  api_key?: string; // Thêm trường api_key để lưu nội dung JSON
};

const { Option } = Select;

const GoogleModal = ({
  visible,
  hideModal,
  onOk,
  loading,
  llmFactory,
}: IModalProps<IAddLlmRequestBody> & { llmFactory: string }) => {
  const [form] = Form.useForm<FieldType>();
  const { t } = useTranslate('setting');
  const [fileList, setFileList] = useState<any[]>([]);

  const modelType = Form.useWatch('model_type', form);
  const isDocumentAI = modelType === 'documentai';

  useEffect(() => {
    if (isDocumentAI) {
      form.setFieldsValue({
        llm_name: 'google-vision-ocr',
        google_service_account_key: undefined,
        max_tokens: undefined,
        api_key: undefined, // Reset api_key khi chọn documentai
      });
    } else {
      form.setFieldsValue({ llm_name: '' });
    }
  }, [modelType, form]);

  const handleOk = async () => {
    try {
      const values = await form.validateFields();
      console.log('api_key before submit:', values.api_key); // Kiểm tra api_key trước khi gửi
      const data = {
        ...values,
        llm_factory: llmFactory,
        ...(isDocumentAI && values.api_key && { api_key: values.api_key }), // Gửi api_key nếu có
        ...(values.max_tokens && { max_tokens: values.max_tokens }),
      };
      onOk?.(data);
    } catch (error) {
      console.error('Validation failed:', error);
    }
  };

  const optionsMap = {
    Default: [
      { value: 'chat', label: 'chat' },
      { value: 'documentai', label: 'documentai' },
    ],
  };

  const regionOptions = [
    { value: 'us', label: 'us' },
    { value: 'eu', label: 'eu' },
    { value: 'asia', label: 'asia' },
  ];

  const getOptions = (factory: string) => optionsMap.Default;

  const handleFileUpload = (file: File) => {
    // Chỉ cho phép file JSON
    if (!file.name.endsWith('.json')) {
      message.error(t('onlyJsonFileAllowed'));
      return false;
    }

    const reader = new FileReader();
    reader.onload = (e) => {
      try {
        const jsonContent = JSON.parse(e.target?.result as string);
        // Lưu nội dung JSON vào api_key trong form
        form.setFieldsValue({ api_key: JSON.stringify(jsonContent) });
        setFileList([{ ...file, status: 'done' }]);
      } catch (error) {
        message.error(t('invalidJsonFile'));
        setFileList([]);
      }
    };
    reader.onerror = () => {
      message.error(t('failedToReadFile'));
      setFileList([]);
    };
    reader.readAsText(file);
    return false; // Ngăn upload tự động
  };

  const uploadProps = {
    onRemove: () => {
      setFileList([]);
      form.setFieldsValue({ api_key: undefined }); // Xóa api_key khi xóa file
    },
    beforeUpload: handleFileUpload,
    fileList,
    accept: '.json',
  };

  return (
    <Modal
      title={t('addLlmTitle', { name: llmFactory })}
      open={visible}
      onOk={handleOk}
      onCancel={hideModal}
      okButtonProps={{ loading }}
    >
      <Form
        name="basic"
        style={{ maxWidth: 600 }}
        autoComplete="off"
        layout={'vertical'}
        form={form}
      >
        <Form.Item<FieldType>
          label={t('modelType')}
          name="model_type"
          initialValue={'documentai'}
          rules={[{ required: true, message: t('modelTypeMessage') }]}
        >
          <Select placeholder={t('modelTypeMessage')}>
            {getOptions(llmFactory).map((option) => (
              <Option key={option.value} value={option.value}>
                {option.label}
              </Option>
            ))}
          </Select>
        </Form.Item>

        <Form.Item<FieldType>
          label={t('modelID')}
          name="llm_name"
          rules={[{ required: true, message: t('GoogleModelIDMessage') }]}
        >
          <Input
            placeholder={
              isDocumentAI ? 'google-vision-ocr' : t('GoogleModelIDMessage')
            }
            disabled={isDocumentAI}
          />
        </Form.Item>

        <Form.Item<FieldType>
          label={t('addGoogleProjectID')}
          name="google_project_id"
          initialValue={'609242422756'}
          rules={[{ required: true, message: t('GoogleProjectIDMessage') }]}
        >
          <Input placeholder={t('GoogleProjectIDMessage')} />
        </Form.Item>

        <Form.Item<FieldType>
          label={t('addGoogleRegion')}
          name="google_region"
          initialValue={'us'}
          rules={[{ required: true, message: t('GoogleRegionMessage') }]}
        >
          <Select placeholder={t('GoogleRegionMessage')}>
            {regionOptions.map((option) => (
              <Option key={option.value} value={option.value}>
                {option.label}
              </Option>
            ))}
          </Select>
        </Form.Item>

        <Form.Item<FieldType>
          label={t('addGoogleProcessorID')}
          name="google_processor_id"
          initialValue={'925344e32ab53f4a'}
          rules={[{ required: true, message: t('GoogleProcessorIDMessage') }]}
        >
          <Input placeholder={t('GoogleProcessorIDMessage')} />
        </Form.Item>

        {isDocumentAI ? (
          <Form.Item
            label={t('applicationDefaultCredentials')}
            name="api_key" // Liên kết với api_key trong form
            rules={[{ required: true, message: t('credentialsFileMessage') }]}
          >
            <Upload {...uploadProps}>
              <Button icon={<UploadOutlined />}>
                {t('uploadJsonCredentials')}
              </Button>
            </Upload>
          </Form.Item>
        ) : (
          <>
            <Form.Item<FieldType>
              label={t('addGoogleServiceAccountKey')}
              name="google_service_account_key"
            >
              <Input placeholder={t('GoogleServiceAccountKeyMessage')} />
            </Form.Item>

            <Form.Item<FieldType>
              label={t('maxTokens')}
              name="max_tokens"
              rules={[
                { required: true, message: t('maxTokensMessage') },
                { type: 'number', message: t('maxTokensInvalidMessage') },
                ({ getFieldValue }) => ({
                  validator(_, value) {
                    if (value !== undefined && value < 0) {
                      return Promise.reject(
                        new Error(t('maxTokensMinMessage')),
                      );
                    }
                    return Promise.resolve();
                  },
                }),
              ]}
            >
              <InputNumber
                placeholder={t('maxTokensTip')}
                style={{ width: '100%' }}
              />
            </Form.Item>
          </>
        )}
      </Form>
    </Modal>
  );
};

export default GoogleModal;
