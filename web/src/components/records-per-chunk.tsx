import { useTranslate } from '@/hooks/common-hooks';
import { Form, InputNumber } from 'antd';

interface IProps {
  initialValue?: number;
}

const RecordsPerChunk = ({ initialValue = 1 }: IProps) => {
  const { t } = useTranslate('knowledgeConfiguration');

  return (
    <Form.Item label={t('recordsPerChunk')} tooltip={t('recordsPerChunkTip')}>
      <Form.Item
        name={['parser_config', 'records_per_chunk']}
        noStyle
        initialValue={initialValue}
        rules={[{ required: true, message: 'Please enter records per chunk' }]}
      >
        <InputNumber
          min={1}
          max={100}
          style={{ width: '100%' }}
          placeholder="Enter records per chunk (default: 1)"
        />
      </Form.Item>
    </Form.Item>
  );
};

export default RecordsPerChunk;
