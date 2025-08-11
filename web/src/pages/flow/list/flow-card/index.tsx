import { formatDate } from '@/utils/date';
import {
  CalendarOutlined,
  DeleteOutlined,
  EditOutlined,
  MoreOutlined,
} from '@ant-design/icons';
import { Card, Dropdown, MenuProps, Space, Typography } from 'antd';
import { useNavigate } from 'umi';

import RenameModal from '@/components/rename-modal';
import { useShowDeleteConfirm } from '@/hooks/common-hooks';
import { useDeleteFlow, useRenameFlow } from '@/hooks/flow-hooks';
import { IFlow } from '@/interfaces/database/flow';
import { useTranslation } from 'react-i18next';
import GraphAvatar from '../graph-avatar';
import styles from './index.less';

interface IProps {
  item: IFlow;
}

const FlowCard = ({ item }: IProps) => {
  const navigate = useNavigate();
  const { deleteFlow } = useDeleteFlow();
  const { t } = useTranslation();
  const showDeleteConfirm = useShowDeleteConfirm();
  const {
    flowRenameLoading,
    initialFlowName,
    onFlowRenameOk,
    flowRenameVisible,
    hideFlowRenameModal,
    showFlowRenameModal,
  } = useRenameFlow();

  const handleCardClick = () => {
    navigate(`/flow/${item.id}`);
  };

  const handleDropdownMenuClick: MenuProps['onClick'] = ({ domEvent, key }) => {
    domEvent?.preventDefault();
    domEvent?.stopPropagation();

    if (key === 'rename') {
      showFlowRenameModal(item);
    } else if (key === 'delete') {
      showDeleteConfirm({ onOk: () => deleteFlow([item.id]) });
    }
  };

  const menuItems: MenuProps['items'] = [
    {
      key: 'rename',
      label: (
        <Space>
          <EditOutlined />
          {t('common.rename')}
        </Space>
      ),
    },
    { type: 'divider' },
    {
      key: 'delete',
      label: (
        <Space>
          <DeleteOutlined />
          {t('common.delete')}
        </Space>
      ),
    },
  ];

  return (
    <>
      <Card className={styles.card} onClick={handleCardClick}>
        <div className={styles.container}>
          <div className={styles.content}>
            <GraphAvatar avatar={item.avatar}></GraphAvatar>
            <Dropdown
              menu={{
                items: menuItems,
                onClick: handleDropdownMenuClick,
              }}
            >
              <span style={{ cursor: 'pointer' }}>
                <MoreOutlined
                  rotate={90}
                  style={{
                    fontSize: 30,
                    color: 'gray',
                    height: 24,
                  }}
                />
              </span>
            </Dropdown>
          </div>
          <div className={styles.titleWrapper}>
            <Typography.Title
              className={styles.title}
              ellipsis={{ tooltip: item.title }}
            >
              {item.title}
            </Typography.Title>
            <p>{item.description}</p>
          </div>
          <div className={styles.footer}>
            <div className={styles.bottom}>
              <div className={styles.bottomLeft}>
                <CalendarOutlined className={styles.leftIcon} />
                <span className={styles.rightText}>
                  {formatDate(item.update_time)}
                </span>
              </div>
            </div>
          </div>
        </div>
      </Card>

      {flowRenameVisible && (
        <RenameModal
          visible={flowRenameVisible}
          hideModal={hideFlowRenameModal}
          onOk={onFlowRenameOk}
          initialName={initialFlowName}
          loading={flowRenameLoading}
        />
      )}
    </>
  );
};

export default FlowCard;
