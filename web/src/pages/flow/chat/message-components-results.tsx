import { useFetchFlow } from '@/hooks/flow-hooks';
import { DSLComponents } from '@/interfaces/database/flow';
import { EyeInvisibleOutlined, EyeOutlined } from '@ant-design/icons';
import { Button, Card, Collapse } from 'antd';
import React, { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import JsonView from 'react18-json-view';
import 'react18-json-view/src/style.css';
import { Operator } from '../constant';
import { useReplaceIdWithText } from '../hooks';
import { useGetComponentLabelByValue } from '../hooks/use-get-begin-query';
import useGraphStore from '../store';
import styles from './message-components-results.less';

const { Panel } = Collapse;

interface ComponentResult {
  id: string;
  name: string;
  componentName: string;
  inputs: Array<{ component_id: string; content: string }>;
  output: any;
  executionOrder: number;
}

interface MessageComponentsResultsProps {
  messageIndex: number;
  messageId?: string;
  isFirstAssistantMessage?: boolean; // Flag to identify prologue message
}

const MessageComponentsResults: React.FC<MessageComponentsResultsProps> = ({
  messageIndex,
  messageId,
  isFirstAssistantMessage = false,
}) => {
  const { t } = useTranslation();
  const [isVisible, setIsVisible] = useState(false);
  const [expandedPanels, setExpandedPanels] = useState<string[]>([]);

  const { data: flowData, loading } = useFetchFlow();
  const nodes = useGraphStore((state) => state.nodes);

  const componentResults = useMemo(() => {
    if (!flowData?.dsl?.components || !flowData?.dsl?.path) return [];

    // Don't show components for the first assistant message (prologue from Begin component)
    if (isFirstAssistantMessage) {
      return [];
    }

    const components: DSLComponents = flowData.dsl.components;
    const paths = flowData.dsl.path || [];
    const results: ComponentResult[] = [];

    // messageIndex starts from 0 for first user interaction
    // paths[0] = prologue execution, paths[1] = first user interaction, etc.
    const actualPathIndex = messageIndex + 1; // Add 1 to skip prologue path

    if (actualPathIndex >= paths.length) {
      return [];
    }

    // Get the specific path for this message
    const currentPath = paths[actualPathIndex] || [];
    const executedComponents = new Set(currentPath);

    // Build execution order for components in this specific path
    // Use the actual order from currentPath which reflects console execution order
    const executionOrder: Record<string, number> = {};
    currentPath.forEach((componentId: string, index: number) => {
      executionOrder[componentId] = index;
    });

    Object.entries(components).forEach(([id, component]) => {
      // Skip certain operators that don't produce meaningful results
      if (
        [Operator.Begin, Operator.Note].includes(
          component.obj.component_name as Operator,
        )
      ) {
        return;
      }

      // Only show components that were executed in this message cycle
      if (!executedComponents.has(id)) {
        return;
      }

      // Get inputs and outputs from the component object params
      const inputs = Array.isArray(component.obj.params?.inputs)
        ? component.obj.params.inputs
        : [];
      const output = component.obj.params?.output || {};

      // Get component name from nodes or use id as fallback
      const componentName = component.obj.component_name;

      // Only include components that have been executed (have inputs or output)
      const hasInputs = Array.isArray(inputs) && inputs.length > 0;
      const hasOutput =
        output && typeof output === 'object' && Object.keys(output).length > 0;

      if (hasInputs || hasOutput) {
        // Get display name from nodes
        const node = nodes.find((n) => n.id === id);
        const displayName = node?.data?.name || id;

        // Try to find execution order by component ID or component name
        let execOrder = executionOrder[id];
        if (execOrder === undefined) {
          // If not found by ID, try to find by partial match
          const pathEntry = Object.entries(executionOrder).find(([pathId]) => {
            const pathLower = pathId.toLowerCase();
            const compLower = componentName.toLowerCase();
            const nameLower = displayName.toLowerCase();

            return (
              pathLower.includes(compLower) ||
              pathLower.includes(nameLower) ||
              (compLower.includes('refine') && pathLower.includes('refine')) ||
              (compLower.includes('rewrite') && pathLower.includes('refine')) ||
              (compLower === 'retrieval' && pathLower.includes('retrieval')) ||
              (compLower === 'generate' && pathLower.includes('generate')) ||
              (compLower === 'exesql' && pathLower.includes('exesql')) ||
              (compLower === 'answer' && pathLower.includes('answer'))
            );
          });
          execOrder = pathEntry ? pathEntry[1] : 999;
        }

        results.push({
          id,
          name: displayName,
          componentName: componentName,
          inputs: inputs as Array<{ component_id: string; content: string }>,
          output,
          executionOrder: execOrder,
        });
      }
    });

    // Sort by actual execution order from currentPath
    const sortedResults = results.sort((a, b) => {
      return a.executionOrder - b.executionOrder;
    });

    return sortedResults;
  }, [flowData, nodes, messageIndex]);

  const toggleVisibility = () => {
    setIsVisible(!isVisible);
  };

  const toggleExpandAll = () => {
    if (expandedPanels.length === componentResults.length) {
      setExpandedPanels([]);
    } else {
      setExpandedPanels(componentResults.map((r) => r.id));
    }
  };

  if (loading) return null;

  if (componentResults.length === 0) {
    return null;
  }

  return (
    <div className={styles.messageComponentsResults}>
      <div className={styles.header}>
        <Button
          type="text"
          size="small"
          icon={isVisible ? <EyeInvisibleOutlined /> : <EyeOutlined />}
          onClick={toggleVisibility}
          className={styles.toggleButton}
        >
          {isVisible
            ? t('flow.hideComponentResults')
            : t('flow.showComponentResults')}
          ({componentResults.length})
        </Button>
      </div>

      {isVisible && (
        <Card className={styles.resultsContainer} size="small">
          <div className={styles.cardHeader}>
            <h5>{t('flow.executionResults')}</h5>
            {componentResults.length > 1 && (
              <Button size="small" onClick={toggleExpandAll}>
                {expandedPanels.length === componentResults.length
                  ? t('flow.collapseAll')
                  : t('flow.expandAll')}
              </Button>
            )}
          </div>

          <Collapse
            activeKey={expandedPanels}
            onChange={(keys) =>
              setExpandedPanels(Array.isArray(keys) ? keys : [keys])
            }
            className={styles.collapse}
            size="small"
          >
            {componentResults.map((result, index) => (
              <Panel
                key={result.id}
                header={
                  <div className={styles.panelHeader}>
                    <span className={styles.componentName}>{result.name}</span>
                    <span className={styles.componentType}>
                      ({result.componentName})
                    </span>
                    <span className={styles.executionOrder}>#{index + 1}</span>
                  </div>
                }
                className={styles.panel}
              >
                <ComponentResultContent result={result} />
              </Panel>
            ))}
          </Collapse>
        </Card>
      )}
    </div>
  );
};

interface ComponentResultContentProps {
  result: ComponentResult;
}

const ComponentResultContent: React.FC<ComponentResultContentProps> = ({
  result,
}) => {
  const { t } = useTranslation();
  const { replacedOutput } = useReplaceIdWithText(result.output);
  const getLabel = useGetComponentLabelByValue(result.id);

  return (
    <div className={styles.resultContent}>
      {result.inputs.length > 0 && (
        <div className={styles.section}>
          <h6>{t('flow.inputs')}</h6>
          <div className={styles.inputsList}>
            {result.inputs.map((input, idx) => (
              <div key={idx} className={styles.inputItem}>
                <strong>
                  {getLabel(input.component_id) ||
                    input.component_id ||
                    t('flow.userInput')}
                  :
                </strong>
                <div className={styles.inputContent}>{input.content}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {Object.keys(result.output).length > 0 && (
        <div className={styles.section}>
          <h6>{t('flow.output')}</h6>
          <div className={styles.outputContainer}>
            <JsonView
              src={replacedOutput}
              displaySize={20}
              collapsed={2}
              className={styles.jsonView}
            />
          </div>
        </div>
      )}

      {result.inputs.length === 0 &&
        Object.keys(result.output).length === 0 && (
          <div className={styles.noData}>{t('flow.noDataAvailable')}</div>
        )}
    </div>
  );
};

export default MessageComponentsResults;
