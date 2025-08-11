import MessageItem from '@/components/message-item';
import { MessageType } from '@/constants/chat';
import { useGetFileIcon } from '@/pages/chat/hooks';
import { buildMessageItemReference } from '@/pages/chat/utils';
import { Flex, Spin } from 'antd';

import { useSendNextMessage } from './hooks';
import MessageComponentsResults from './message-components-results';

import MessageInput from '@/components/message-input';
import PdfDrawer from '@/components/pdf-drawer';
import { useClickDrawer } from '@/components/pdf-drawer/hooks';
import { useFetchFlow } from '@/hooks/flow-hooks';
import { useFetchUserInfo } from '@/hooks/user-setting-hooks';
import { buildMessageUuidWithRole } from '@/utils/chat';
import styles from './index.less';

const FlowChatBox = () => {
  const {
    sendLoading,
    handleInputChange,
    handlePressEnter,
    value,
    loading,
    ref,
    derivedMessages,
    reference,
    conversationId,
    createConversationBeforeUploadDocument,
  } = useSendNextMessage();

  const { visible, hideModal, documentId, selectedChunk, clickDocumentButton } =
    useClickDrawer();
  useGetFileIcon();
  const { data: userInfo } = useFetchUserInfo();
  const { data: canvasInfo } = useFetchFlow();

  return (
    <>
      <Flex flex={1} className={styles.chatContainer} vertical>
        <Flex flex={1} vertical className={styles.messageContainer}>
          <div>
            <Spin spinning={loading}>
              {derivedMessages?.map((message, i) => {
                const isAssistant = message.role === MessageType.Assistant;
                // Count assistant messages to determine if this is the first one (prologue)
                const assistantMessageCount = derivedMessages
                  .slice(0, i + 1)
                  .filter((m) => m.role === MessageType.Assistant).length;
                const isFirstAssistantMessage =
                  isAssistant && assistantMessageCount === 1;

                // Calculate proper messageIndex for flow execution mapping
                // Skip the first assistant message (prologue), start counting from user interactions
                let messageIndex = 0;
                if (!isFirstAssistantMessage && isAssistant) {
                  messageIndex = Math.floor(i / 2); // Every user+assistant pair = 1 execution cycle
                }

                return (
                  <div key={buildMessageUuidWithRole(message)}>
                    <MessageItem
                      loading={
                        isAssistant &&
                        sendLoading &&
                        derivedMessages.length - 1 === i
                      }
                      nickname={userInfo.nickname}
                      avatar={userInfo.avatar}
                      avatarDialog={canvasInfo.avatar}
                      item={message}
                      reference={buildMessageItemReference(
                        { message: derivedMessages, reference },
                        message,
                      )}
                      clickDocumentButton={clickDocumentButton}
                      index={i}
                      showLikeButton={false}
                      sendLoading={sendLoading}
                    ></MessageItem>
                    {isAssistant && (
                      <MessageComponentsResults
                        messageIndex={messageIndex}
                        messageId={message.id}
                        isFirstAssistantMessage={isFirstAssistantMessage}
                      />
                    )}
                  </div>
                );
              })}
            </Spin>
          </div>
          <div ref={ref} />
        </Flex>
        <MessageInput
          showUploadIcon={true}
          value={value}
          sendLoading={sendLoading}
          disabled={false}
          sendDisabled={sendLoading}
          conversationId={conversationId}
          onPressEnter={handlePressEnter}
          onInputChange={handleInputChange}
          createConversationBeforeUploadDocument={
            createConversationBeforeUploadDocument
          }
          uploadMethod="flow_upload_and_parse"
        />
      </Flex>
      <PdfDrawer
        visible={visible}
        hideModal={hideModal}
        documentId={documentId}
        chunk={selectedChunk}
      ></PdfDrawer>
    </>
  );
};

export default FlowChatBox;
