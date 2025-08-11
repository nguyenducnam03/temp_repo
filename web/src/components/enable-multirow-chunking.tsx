import { useTranslate } from '@/hooks/common-hooks';
import { Checkbox, Form } from 'antd';

interface IProps {
  initialValue?: boolean;
  onChange?: (checked: boolean) => void;
}

const EnableMultiRowChunking = ({ initialValue = false, onChange }: IProps) => {
  const { t } = useTranslate('knowledgeConfiguration');

  return (
    <Form.Item
      label={t('enableMultiRowChunking')}
      tooltip={t('enableMultiRowChunkingTip')}
    >
      <Form.Item
        name={['parser_config', 'enable_multirow_chunking']}
        noStyle
        initialValue={initialValue}
        valuePropName="checked"
      >
        <Checkbox onChange={(e) => onChange?.(e.target.checked)} />
      </Form.Item>
    </Form.Item>
  );
};

export default EnableMultiRowChunking;
