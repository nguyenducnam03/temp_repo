import { useTranslate } from '@/hooks/common-hooks';
import { Form, InputNumber } from 'antd';

interface IProps {
  initialValue?: number;
}

const OverlapRows = ({ initialValue = 0 }: IProps) => {
  const { t } = useTranslate('knowledgeConfiguration');

  return (
    <Form.Item label={t('overlapRows')} tooltip={t('overlapRowsTip')}>
      <Form.Item
        name={['parser_config', 'overlap']}
        noStyle
        initialValue={initialValue}
        rules={[{ required: true, message: 'Please enter overlap rows' }]}
      >
        <InputNumber
          min={0}
          max={50}
          style={{ width: '100%' }}
          placeholder="Enter overlap rows (default: 0)"
        />
      </Form.Item>
    </Form.Item>
  );
};

export default OverlapRows;
