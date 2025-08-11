import ChunkSize from '@/components/chunk-size';
import EnableMultiRowChunking from '@/components/enable-multirow-chunking';
import MaxTokenNumber from '@/components/max-token-number';
import { IModalManagerChildrenProps } from '@/components/modal-manager';
import OverlapRows from '@/components/overlap-rows';
import RecordsPerChunk from '@/components/records-per-chunk';
import TokenOverlap from '@/components/token-overlap';
import {
  MinusCircleOutlined,
  PlusOutlined,
  QuestionCircleOutlined,
} from '@ant-design/icons';
import {
  Button,
  Checkbox,
  Divider,
  Form,
  InputNumber,
  Modal,
  Select,
  Space,
  Tooltip,
} from 'antd';
import omit from 'lodash/omit';
import React, { useEffect, useMemo, useState } from 'react';
import { useFetchParserListOnMount, useShowAutoKeywords } from './hooks';

import { DocumentParserType } from '@/constants/knowledge';
import { useTranslate } from '@/hooks/common-hooks';
import { IParserConfig } from '@/interfaces/database/document';
import { IChangeParserConfigRequestBody } from '@/interfaces/request/document';
import { DatasetConfigurationContainer } from '../dataset-configuration-container';
import Delimiter from '../delimiter';
import EntityTypesItem from '../entity-types-item';
import LayoutRecognize from '../layout-recognize';
import styles from './index.less';

interface IProps extends Omit<IModalManagerChildrenProps, 'showModal'> {
  loading: boolean;
  onOk: (
    parserId: DocumentParserType | undefined,
    parserConfig: IChangeParserConfigRequestBody,
  ) => void;
  showModal?(): void;
  parserId: DocumentParserType;
  parserConfig: IParserConfig;
  documentExtension: string;
  documentId: string;
}

const hidePagesChunkMethods = [
  DocumentParserType.Qa,
  DocumentParserType.Table,
  DocumentParserType.Picture,
  DocumentParserType.Resume,
  DocumentParserType.One,
  DocumentParserType.KnowledgeGraph,
  DocumentParserType.TextSplitter,
  DocumentParserType.PageChunking,
];

const ChunkMethodModal: React.FC<IProps> = ({
  documentId,
  parserId,
  onOk,
  hideModal,
  visible,
  documentExtension,
  parserConfig,
  loading,
}) => {
  const [form] = Form.useForm();
  const [enableMultiRowChunking, setEnableMultiRowChunking] = useState(false);
  const [enableAdvancedTableChunking, setEnableAdvancedTableChunking] = useState(false);
  const { parserList, handleChange, selectedTag } = useFetchParserListOnMount(
    documentId,
    parserId,
    documentExtension,
    form,
  );
  const { t } = useTranslate('knowledgeDetails');

  const handleOk = async () => {
    const values = await form.validateFields();
    const parser_config = {
      ...values.parser_config,
      pages: values.pages?.map((x: any) => [x.from, x.to]) ?? [],
      // Add advanced table chunking configuration for PDFs
      enable_advanced_table_chunking: enableAdvancedTableChunking,
      // When advanced table chunking is enabled, automatically enable multirow chunking
      enable_multirow_chunking: enableAdvancedTableChunking,
    };
    onOk(selectedTag, parser_config);
  };

  const isPdf = documentExtension === 'pdf';

  const showPages = useMemo(() => {
    return isPdf && hidePagesChunkMethods.every((x) => x !== selectedTag);
  }, [selectedTag, isPdf]);

  const showOne = useMemo(() => {
    return (
      isPdf &&
      hidePagesChunkMethods
        .filter((x) => x !== DocumentParserType.One)
        .every((x) => x !== selectedTag)
    );
  }, [selectedTag, isPdf]);

  const showSplitter = selectedTag === DocumentParserType.TextSplitter;

  const showPageChunking = selectedTag === DocumentParserType.PageChunking;

  const showTable = selectedTag === DocumentParserType.Table;

  const showMaxTokenNumber =
    selectedTag === DocumentParserType.Naive ||
    selectedTag === DocumentParserType.KnowledgeGraph ||
    selectedTag === DocumentParserType.TextSplitter;

  const showEntityTypes = selectedTag === DocumentParserType.KnowledgeGraph;

  const showExcelToHtml =
    selectedTag === DocumentParserType.Naive && documentExtension === 'xlsx';

  const showDelimiters =
    selectedTag === DocumentParserType.Naive ||
    selectedTag === DocumentParserType.KnowledgeGraph;

  const showAutoKeywords = useShowAutoKeywords();

  const afterClose = () => {
    form.resetFields();
  };

  useEffect(() => {
    if (visible) {
      const pages =
        parserConfig?.pages?.map((x) => ({ from: x[0], to: x[1] })) ?? [];
      form.setFieldsValue({
        pages: pages.length > 0 ? pages : [{ from: 1, to: 1024 }],
        parser_config: omit(parserConfig, 'pages'),
      });
      
      // Initialize advanced table chunking state from parser config
      setEnableAdvancedTableChunking(parserConfig?.enable_advanced_table_chunking || false);
      setEnableMultiRowChunking(parserConfig?.enable_multirow_chunking || false);
    }
  }, [form, parserConfig, visible]);

  return (
    <Modal
      title={t('chunkMethod')}
      open={visible}
      onOk={handleOk}
      onCancel={hideModal}
      afterClose={afterClose}
      confirmLoading={loading}
      width={700}
    >
      <Space size={[0, 8]} wrap>
        <Form.Item label={t('chunkMethod')} className={styles.chunkMethod}>
          <Select
            style={{ width: 160 }}
            onChange={handleChange}
            value={selectedTag}
            options={parserList}
          />
        </Form.Item>
      </Space>
      <Divider></Divider>
      <Form
        name="dynamic_form_nest_item"
        autoComplete="off"
        form={form}
        className="space-y-4"
      >
        {showPages && (
          <>
            <Space>
              <p>{t('pageRanges')}:</p>
              <Tooltip title={t('pageRangesTip')}>
                <QuestionCircleOutlined
                  className={styles.questionIcon}
                ></QuestionCircleOutlined>
              </Tooltip>
            </Space>
            <Form.List name="pages">
              {(fields, { add, remove }) => (
                <>
                  {fields.map(({ key, name, ...restField }) => (
                    <Space
                      key={key}
                      style={{
                        display: 'flex',
                      }}
                      align="baseline"
                    >
                      <Form.Item
                        {...restField}
                        name={[name, 'from']}
                        dependencies={name > 0 ? [name - 1, 'to'] : []}
                        rules={[
                          {
                            required: true,
                            message: t('fromMessage'),
                          },
                          ({ getFieldValue }) => ({
                            validator(_, value) {
                              if (
                                name === 0 ||
                                !value ||
                                getFieldValue(['pages', name - 1, 'to']) < value
                              ) {
                                return Promise.resolve();
                              }
                              return Promise.reject(
                                new Error(t('greaterThanPrevious')),
                              );
                            },
                          }),
                        ]}
                      >
                        <InputNumber
                          placeholder={t('fromPlaceholder')}
                          min={0}
                          precision={0}
                          className={styles.pageInputNumber}
                        />
                      </Form.Item>
                      <Form.Item
                        {...restField}
                        name={[name, 'to']}
                        dependencies={[name, 'from']}
                        rules={[
                          {
                            required: true,
                            message: t('toMessage'),
                          },
                          ({ getFieldValue }) => ({
                            validator(_, value) {
                              if (
                                !value ||
                                getFieldValue(['pages', name, 'from']) < value
                              ) {
                                return Promise.resolve();
                              }
                              return Promise.reject(
                                new Error(t('greaterThan')),
                              );
                            },
                          }),
                        ]}
                      >
                        <InputNumber
                          placeholder={t('toPlaceholder')}
                          min={0}
                          precision={0}
                          className={styles.pageInputNumber}
                        />
                      </Form.Item>
                      {name > 0 && (
                        <MinusCircleOutlined onClick={() => remove(name)} />
                      )}
                    </Space>
                  ))}
                  <Form.Item>
                    <Button
                      type="dashed"
                      onClick={() => add()}
                      block
                      icon={<PlusOutlined />}
                    >
                      {t('addPage')}
                    </Button>
                  </Form.Item>
                </>
              )}
            </Form.List>
          </>
        )}

        {showPages && (
          <Form.Item
            noStyle
            dependencies={[['parser_config', 'layout_recognize']]}
          >
            {({ getFieldValue }) =>
              getFieldValue(['parser_config', 'layout_recognize']) && (
                <Form.Item
                  name={['parser_config', 'task_page_size']}
                  label={t('taskPageSize')}
                  tooltip={t('taskPageSizeTip')}
                  initialValue={12}
                  rules={[
                    {
                      required: true,
                      message: t('taskPageSizeMessage'),
                    },
                  ]}
                >
                  <InputNumber min={1} max={128} />
                </Form.Item>
              )
            }
          </Form.Item>
        )}
        <DatasetConfigurationContainer
          show={
            showOne || showMaxTokenNumber || showSplitter || showPageChunking
          }
        >
          {showOne && <LayoutRecognize></LayoutRecognize>}
          {showPageChunking && (
            <>
              <LayoutRecognize></LayoutRecognize>
              <div
                style={{
                  padding: '16px 0',
                  textAlign: 'center',
                  color: '#666',
                }}
              >
                <p>PageChunking splits PDF documents by pages.</p>
                <p>
                  Select an OCR Engine above, or leave empty to use default PDF
                  Parser.
                </p>
              </div>
            </>
          )}
          {showMaxTokenNumber &&
            selectedTag !== DocumentParserType.TextSplitter && (
              <>
                <MaxTokenNumber
                  max={
                    selectedTag === DocumentParserType.KnowledgeGraph
                      ? 8192 * 2
                      : 2048
                  }
                ></MaxTokenNumber>
                {showDelimiters && <Delimiter></Delimiter>}
              </>
            )}
          {showSplitter && (
            <>
              <ChunkSize initialValue={1000} />
              <TokenOverlap initialValue={100} />
              <Delimiter></Delimiter>
            </>
          )}
        </DatasetConfigurationContainer>

        {/* PDF Advanced Table Chunking Configuration */}
        {isPdf && (
          <DatasetConfigurationContainer show={true}>
            <div className="space-y-4">
              <div>
                <div className="flex items-center space-x-2">
                  <Checkbox
                    checked={enableAdvancedTableChunking}
                    onChange={(e) => setEnableAdvancedTableChunking(e.target.checked)}
                  >
                    <span className="text-sm font-medium">
                      {t('enableAdvancedTableChunking')}
                    </span>
                  </Checkbox>
                  <Tooltip title={t('enableAdvancedTableChunkingTip')}>
                    <QuestionCircleOutlined className={styles.questionIcon} />
                  </Tooltip>
                </div>
                <p className="text-xs text-gray-500 mt-1 ml-6">
                  {t('advancedTableChunkingDescription')}
                </p>
              </div>
              {enableAdvancedTableChunking && (
                <div className="space-y-4 pl-6 border-l-2 border-blue-200">
                  <div className="space-y-4">
                    <RecordsPerChunk initialValue={1} />
                    <OverlapRows initialValue={0} />
                  </div>
                </div>
              )}
            </div>
          </DatasetConfigurationContainer>
        )}

        {/* Table Configuration - Outside container */}
        {showTable && (
          <div className="space-y-4">
            <EnableMultiRowChunking
              initialValue={false}
              onChange={setEnableMultiRowChunking}
            />
            {enableMultiRowChunking && (
              <div className="space-y-4">
                <RecordsPerChunk initialValue={1} />
                <OverlapRows initialValue={0} />
              </div>
            )}
          </div>
        )}

        {/* <DatasetConfigurationContainer
          show={showAutoKeywords(selectedTag) || showExcelToHtml}
        >
          {showAutoKeywords(selectedTag) && (
            <>
              <AutoKeywordsItem></AutoKeywordsItem>
              <AutoQuestionsItem></AutoQuestionsItem>
            </>
          )}
          {showExcelToHtml && <ExcelToHtml></ExcelToHtml>}
        </DatasetConfigurationContainer> */}
        {/* {showRaptorParseConfiguration(selectedTag) && (
          <DatasetConfigurationContainer>
            <ParseConfiguration></ParseConfiguration>
          </DatasetConfigurationContainer>
        )}
        {showGraphRagItems(selectedTag) && <GraphRagItems></GraphRagItems>} */}
        {showEntityTypes && <EntityTypesItem></EntityTypesItem>}
      </Form>
    </Modal>
  );
};
export default ChunkMethodModal;
