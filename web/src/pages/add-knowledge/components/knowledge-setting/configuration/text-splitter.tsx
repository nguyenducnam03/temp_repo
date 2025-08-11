import ChunkSize from '@/components/chunk-size';
import { DatasetConfigurationContainer } from '@/components/dataset-configuration-container';
import Delimiter from '@/components/delimiter';
import LayoutRecognize from '@/components/layout-recognize';
import TokenOverlap from '@/components/token-overlap';
import { useTranslate } from '@/hooks/common-hooks';
import { Divider } from 'antd';

export function TextSplitterConfiguration() {
  const { t } = useTranslate('knowledgeDetails');

  return (
    <section className="space-y-4 mb-4">
      <DatasetConfigurationContainer>
        <LayoutRecognize />
        <ChunkSize initialValue={1000} />
        <TokenOverlap initialValue={100} />
        <Delimiter />
      </DatasetConfigurationContainer>
      <Divider />
    </section>
  );
}
