import { DatasetConfigurationContainer } from '@/components/dataset-configuration-container';
import LayoutRecognize from '@/components/layout-recognize';
import MaxTokenNumber from '@/components/max-token-number';
import { Divider } from 'antd';
import { ChunkMethodItem, EmbeddingModelItem } from './common-item';
import FileTypeParserItem from './file-type-parser-item';

export function NaiveConfiguration() {
  return (
    <section className="space-y-4 mb-4">
      <DatasetConfigurationContainer>
        <LayoutRecognize></LayoutRecognize>
        <EmbeddingModelItem></EmbeddingModelItem>
        <ChunkMethodItem></ChunkMethodItem>
        <MaxTokenNumber></MaxTokenNumber>
      </DatasetConfigurationContainer>
      <Divider></Divider>
      <DatasetConfigurationContainer>
        <FileTypeParserItem></FileTypeParserItem>
      </DatasetConfigurationContainer>
    </section>
  );
}
