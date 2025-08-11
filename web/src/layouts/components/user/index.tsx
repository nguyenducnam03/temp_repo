import { useFetchUserInfo } from '@/hooks/user-setting-hooks';
import { Avatar } from 'antd';
import React from 'react';
import { history } from 'umi';

import styles from '../../index.less';

function stringToColor(str: string): string {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = str.charCodeAt(i) + ((hash << 5) - hash);
  }
  const hue = Math.abs(hash) % 360;
  return `hsl(${hue}, 70%, 60%)`;
}

const App: React.FC = () => {
  const { data: userInfo } = useFetchUserInfo();

  const toSetting = () => {
    history.push('/user-setting');
  };
  
  const hasAvatar = Boolean(userInfo?.avatar);
  const backgroundColor = userInfo?.nickname
    ? stringToColor(userInfo.nickname)
    : '#ccc';

  return (
    <Avatar
      size={32}
      onClick={toSetting}
      className={styles.clickAvailable}
      src={hasAvatar ? userInfo.avatar : undefined}
      style={{
        backgroundColor: hasAvatar ? undefined : backgroundColor,
        color: '#fff',
      }}
    >
      {!hasAvatar && userInfo?.nickname?.charAt(0).toUpperCase()}
    </Avatar>
  );
};

export default App;
