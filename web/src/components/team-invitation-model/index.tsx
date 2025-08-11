import { IModalProps } from '@/interfaces/common';
import { Form, Input, Modal } from 'antd';
import { useTranslation } from 'react-i18next';
import TenantTable from '@/pages/user-setting/setting-team/tenant-table';

const TeamInvitationModal = ({
  visible,
  hideModal,
}: IModalProps<string>) => {
  const { t } = useTranslation();
  return (
    <Modal
      title={t('setting.joinedTeams')}
      open={visible}
      onCancel={hideModal}
      footer={null}
    >      
      <TenantTable hideUpdateDate={true}></TenantTable>
    </Modal>
  );
};

export default TeamInvitationModal;
