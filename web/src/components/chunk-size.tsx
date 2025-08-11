import { useTranslate } from '@/hooks/common-hooks';
import { Form, InputNumber } from 'antd';

interface IProps {
  initialValue?: number;
}

const ChunkSize = ({ initialValue = 1000 }: IProps) => {
  const { t } = useTranslate('knowledgeConfiguration');

  return (
    <Form.Item
      label="Chunk size"
      tooltip="Set the size of each chunk (no limit)"
    >
      <Form.Item
        name={['parser_config', 'chunk_token_num']}
        noStyle
        initialValue={initialValue}
        rules={[{ required: true, message: 'Please enter chunk size' }]}
      >
        <InputNumber
          min={1}
          style={{ width: '100%' }}
          placeholder="Enter chunk size (no limit)"
        />
      </Form.Item>
    </Form.Item>
  );
};

export default ChunkSize;
