import { useTranslate } from '@/hooks/common-hooks';
import { IModalProps } from '@/interfaces/common';
import { Form, Input, Modal } from 'antd';

interface IAddLlmRequestBody {
  api_base: string;
  api_key: string;
  llm_name: string;
  llm_factory?: string;
}

type FieldType = IAddLlmRequestBody;

const AzureAIDocumentIntelligenceModal = ({
  visible,
  hideModal,
  onOk,
  loading,
  llmFactory,
}: IModalProps<IAddLlmRequestBody> & { llmFactory: string }) => {
  const [form] = Form.useForm<FieldType>();

  const { t } = useTranslate('setting');

  const handleOk = async () => {
    const values = await form.validateFields();

    const data = {
      ...values,
      llm_factory: llmFactory,
    };
    console.info(data);

    onOk?.(data);
  };

  return (
    <Modal
      title={t('modify', {
        name: llmFactory || 'Azure AI Document Intelligence',
      })}
      open={visible}
      onOk={handleOk}
      onCancel={hideModal}
      okButtonProps={{ loading }}
      destroyOnClose={true}
    >
      <Form
        name="azure_document_intelligence"
        style={{ maxWidth: 600 }}
        autoComplete="off"
        layout={'vertical'}
        form={form}
        preserve={false}
      >
        <Form.Item<FieldType>
          label={t('AzureEndpoint')}
          name="api_base"
          rules={[{ required: true, message: t('AzureEndpointMessage') }]}
        >
          <Input
            placeholder={t('endpointPlaceholder', {
              defaultValue: t('AzureEndpointMessage'),
            })}
            autoComplete="off"
          />
        </Form.Item>

        <Form.Item<FieldType>
          label={t('apiKey')}
          name="api_key"
          rules={[{ required: true, message: t('apiKeyMessage') }]}
        >
          <Input.Password
            placeholder={t('keyPlaceholder', {
              defaultValue: t('apiKeyMessage'),
            })}
            autoComplete="new-password"
          />
        </Form.Item>

        <Form.Item<FieldType>
          label={t('modelID')}
          name="llm_name"
          rules={[
            { required: true, message: t('AzureDocumentAIModelIdMessage') },
          ]}
        >
          <Input
            placeholder={t('modelIdPlaceholder', {
              defaultValue: t('AzureDocumentAIModelIdMessage'),
            })}
            autoComplete="off"
            id="azure_document_intelligence_model_id"
          />
        </Form.Item>
      </Form>
    </Modal>
  );
};

export default AzureAIDocumentIntelligenceModal;
