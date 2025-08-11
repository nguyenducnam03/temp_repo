import { useTranslate } from '@/hooks/common-hooks';
import { Form, InputNumber } from 'antd';

interface IProps {
  initialValue?: number;
}

const TokenOverlap = ({ initialValue = 100 }: IProps) => {
  const { t } = useTranslate('knowledgeConfiguration');

  return (
    <Form.Item
      label="Token Overlap"
      tooltip="Set the token overlap between chunks"
    >
      <Form.Item
        name={['parser_config', 'token_overlap']}
        noStyle
        initialValue={initialValue}
        rules={[{ required: true, message: 'Please enter token overlap' }]}
      >
        <InputNumber
          min={0}
          style={{ width: '100%' }}
          placeholder="Enter token overlap"
        />
      </Form.Item>
    </Form.Item>
  );
};

export default TokenOverlap;
