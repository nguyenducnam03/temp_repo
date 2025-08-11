import { DatasetConfigurationContainer } from '@/components/dataset-configuration-container';
import OverlapRows from '@/components/overlap-rows';
import PageRank from '@/components/page-rank';
import RecordsPerChunk from '@/components/records-per-chunk';
import { Divider } from 'antd';
import { ChunkMethodItem, EmbeddingModelItem } from './common-item';

export function TableConfiguration() {
  return (
    <>
      <EmbeddingModelItem></EmbeddingModelItem>
      <ChunkMethodItem></ChunkMethodItem>

      <section className="space-y-4 mb-4">
        <DatasetConfigurationContainer>
          <RecordsPerChunk initialValue={1} />
          <OverlapRows initialValue={0} />
        </DatasetConfigurationContainer>
        <Divider />
      </section>

      <PageRank></PageRank>
    </>
  );
}
