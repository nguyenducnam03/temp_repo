import {
  LlmModelType,
  ModelVariableType,
  settledModelVariableMap,
} from '@/constants/knowledge';
import { Flex, Form, InputNumber, Select, Slider, Switch, Tooltip } from 'antd';
import camelCase from 'lodash/camelCase';

import { useTranslate } from '@/hooks/common-hooks';
import { useComposeLlmOptionsByModelTypes } from '@/hooks/llm-hooks';
import { getRealModelName } from '@/utils/llm-util';
import { QuestionCircleOutlined } from '@ant-design/icons';
import { useCallback, useMemo } from 'react';
import styles from './index.less';

interface IProps {
  prefix?: string;
  formItemLayout?: any;
  handleParametersChange?(value: ModelVariableType): void;
}

const LlmSettingItems = ({ prefix, formItemLayout = {} }: IProps) => {
  const form = Form.useFormInstance();
  const { t } = useTranslate('chat');
  const parameterOptions = Object.values(ModelVariableType).map((x) => ({
    label: t(camelCase(x)),
    value: x,
  }));

  const handleParametersChange = useCallback(
    (value: ModelVariableType) => {
      const variable = settledModelVariableMap[value];
      let nextVariable: Record<string, any> = variable;
      if (prefix) {
        nextVariable = { [prefix]: variable };
      }
      form.setFieldsValue(nextVariable);
    },
    [form, prefix],
  );

  const memorizedPrefix = useMemo(() => (prefix ? [prefix] : []), [prefix]);

  const modelOptions = useComposeLlmOptionsByModelTypes([
    LlmModelType.Chat,
    LlmModelType.Image2text,
  ]);

  // Check if the selected model has parameter restrictions
  const isRestrictedModel = useMemo(() => {
    const llmId = form.getFieldValue('llm_id');
    if (!llmId) return false;

    const realModelName = getRealModelName(
      llmId.split('@')[0] || '',
    ).toLowerCase();
    const restrictedModels = [
      'o3',
      'o4-mini',
      'o4-mini-high',
      'gpt-4.1',
      'gpt-4.5-preview',
    ];
    return restrictedModels.some((restricted) =>
      realModelName.includes(restricted),
    );
  }, [form.getFieldValue('llm_id')]);

  // Watch for model changes to update restrictions
  const selectedModel = Form.useWatch('llm_id', form);
  const currentIsRestricted = useMemo(() => {
    if (!selectedModel) return false;

    const realModelName = getRealModelName(
      selectedModel.split('@')[0] || '',
    ).toLowerCase();
    const restrictedModels = [
      'o3',
      'o4-mini',
      'o4-mini-high',
      'gpt-4.1',
      'gpt-4.5-preview',
    ];
    return restrictedModels.some((restricted) =>
      realModelName.includes(restricted),
    );
  }, [selectedModel]);

  const restrictionMessage = t('restrictedModelParameterTip');

  return (
    <>
      <Form.Item
        label={t('model')}
        name="llm_id"
        tooltip={t('modelTip')}
        {...formItemLayout}
        rules={[{ required: true, message: t('modelMessage') }]}
      >
        <Select
          options={modelOptions}
          showSearch
          popupMatchSelectWidth={false}
        />
      </Form.Item>
      <div className="border rounded-md">
        <div className="flex justify-between bg-slate-100 p-2 mb-2">
          <div className="space-x-1 items-center">
            <span className="text-lg font-semibold">{t('freedom')}</span>
            <Tooltip title={t('freedomTip')}>
              <QuestionCircleOutlined></QuestionCircleOutlined>
            </Tooltip>
          </div>
          <div className="w-1/4 min-w-32">
            <Form.Item
              label={t('freedom')}
              name="parameter"
              tooltip={t('freedomTip')}
              initialValue={ModelVariableType.Precise}
              labelCol={{ span: 0 }}
              wrapperCol={{ span: 24 }}
              className="m-0"
            >
              <Select<ModelVariableType>
                options={parameterOptions}
                onChange={handleParametersChange}
                disabled={currentIsRestricted}
              />
            </Form.Item>
          </div>
        </div>

        <div className="pr-2">
          <Form.Item
            label={t('temperature')}
            tooltip={
              currentIsRestricted ? restrictionMessage : t('temperatureTip')
            }
            {...formItemLayout}
          >
            <Flex gap={20} align="center">
              <Form.Item
                name={'temperatureEnabled'}
                valuePropName="checked"
                noStyle
              >
                <Switch size="small" disabled={currentIsRestricted} />
              </Form.Item>
              <Form.Item noStyle dependencies={['temperatureEnabled']}>
                {({ getFieldValue }) => {
                  const switchDisabled = !getFieldValue('temperatureEnabled');
                  const disabled = switchDisabled || currentIsRestricted;
                  return (
                    <>
                      <Flex flex={1}>
                        <Form.Item
                          name={[...memorizedPrefix, 'temperature']}
                          noStyle
                        >
                          <Slider
                            className={styles.variableSlider}
                            max={1}
                            step={0.01}
                            disabled={disabled}
                          />
                        </Form.Item>
                      </Flex>
                      <Form.Item
                        name={[...memorizedPrefix, 'temperature']}
                        noStyle
                      >
                        <InputNumber
                          className={styles.sliderInputNumber}
                          max={1}
                          min={0}
                          step={0.01}
                          disabled={disabled}
                        />
                      </Form.Item>
                    </>
                  );
                }}
              </Form.Item>
            </Flex>
          </Form.Item>
          <Form.Item
            label={t('topP')}
            tooltip={currentIsRestricted ? restrictionMessage : t('topPTip')}
            {...formItemLayout}
          >
            <Flex gap={20} align="center">
              <Form.Item name={'topPEnabled'} valuePropName="checked" noStyle>
                <Switch size="small" disabled={currentIsRestricted} />
              </Form.Item>
              <Form.Item noStyle dependencies={['topPEnabled']}>
                {({ getFieldValue }) => {
                  const switchDisabled = !getFieldValue('topPEnabled');
                  const disabled = switchDisabled || currentIsRestricted;
                  return (
                    <>
                      <Flex flex={1}>
                        <Form.Item name={[...memorizedPrefix, 'top_p']} noStyle>
                          <Slider
                            className={styles.variableSlider}
                            max={1}
                            step={0.01}
                            disabled={disabled}
                          />
                        </Form.Item>
                      </Flex>
                      <Form.Item name={[...memorizedPrefix, 'top_p']} noStyle>
                        <InputNumber
                          className={styles.sliderInputNumber}
                          max={1}
                          min={0}
                          step={0.01}
                          disabled={disabled}
                        />
                      </Form.Item>
                    </>
                  );
                }}
              </Form.Item>
            </Flex>
          </Form.Item>
          <Form.Item
            label={t('presencePenalty')}
            tooltip={
              currentIsRestricted ? restrictionMessage : t('presencePenaltyTip')
            }
            {...formItemLayout}
          >
            <Flex gap={20} align="center">
              <Form.Item
                name={'presencePenaltyEnabled'}
                valuePropName="checked"
                noStyle
              >
                <Switch size="small" disabled={currentIsRestricted} />
              </Form.Item>
              <Form.Item noStyle dependencies={['presencePenaltyEnabled']}>
                {({ getFieldValue }) => {
                  const switchDisabled = !getFieldValue(
                    'presencePenaltyEnabled',
                  );
                  const disabled = switchDisabled || currentIsRestricted;
                  return (
                    <>
                      <Flex flex={1}>
                        <Form.Item
                          name={[...memorizedPrefix, 'presence_penalty']}
                          noStyle
                        >
                          <Slider
                            className={styles.variableSlider}
                            max={1}
                            step={0.01}
                            disabled={disabled}
                          />
                        </Form.Item>
                      </Flex>
                      <Form.Item
                        name={[...memorizedPrefix, 'presence_penalty']}
                        noStyle
                      >
                        <InputNumber
                          className={styles.sliderInputNumber}
                          max={1}
                          min={0}
                          step={0.01}
                          disabled={disabled}
                        />
                      </Form.Item>
                    </>
                  );
                }}
              </Form.Item>
            </Flex>
          </Form.Item>
          <Form.Item
            label={t('frequencyPenalty')}
            tooltip={
              currentIsRestricted
                ? restrictionMessage
                : t('frequencyPenaltyTip')
            }
            {...formItemLayout}
          >
            <Flex gap={20} align="center">
              <Form.Item
                name={'frequencyPenaltyEnabled'}
                valuePropName="checked"
                noStyle
              >
                <Switch size="small" disabled={currentIsRestricted} />
              </Form.Item>
              <Form.Item noStyle dependencies={['frequencyPenaltyEnabled']}>
                {({ getFieldValue }) => {
                  const switchDisabled = !getFieldValue(
                    'frequencyPenaltyEnabled',
                  );
                  const disabled = switchDisabled || currentIsRestricted;
                  return (
                    <>
                      <Flex flex={1}>
                        <Form.Item
                          name={[...memorizedPrefix, 'frequency_penalty']}
                          noStyle
                        >
                          <Slider
                            className={styles.variableSlider}
                            max={1}
                            step={0.01}
                            disabled={disabled}
                          />
                        </Form.Item>
                      </Flex>
                      <Form.Item
                        name={[...memorizedPrefix, 'frequency_penalty']}
                        noStyle
                      >
                        <InputNumber
                          className={styles.sliderInputNumber}
                          max={1}
                          min={0}
                          step={0.01}
                          disabled={disabled}
                        />
                      </Form.Item>
                    </>
                  );
                }}
              </Form.Item>
            </Flex>
          </Form.Item>
        </div>
      </div>
    </>
  );
};

export default LlmSettingItems;
