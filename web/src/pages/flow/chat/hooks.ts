import { MessageType } from '@/constants/chat';
import { useFetchFlow } from '@/hooks/flow-hooks';
import {
  useHandleMessageInputChange,
  useSelectDerivedMessages,
  useSendMessageWithSse,
} from '@/hooks/logic-hooks';
import { Message } from '@/interfaces/database/chat';
import api from '@/utils/api';
import { message } from 'antd';
import trim from 'lodash/trim';
import { useCallback, useEffect } from 'react';
import { useParams } from 'umi';
import { v4 as uuid } from 'uuid';
import { receiveMessageError } from '../utils';

const antMessage = message;

let flowFileMapping: { [docId: string]: string } = {};

const addFileMapping = (docId: string, fileName: string) => {
  flowFileMapping[docId] = fileName;
};

export const getFlowFileName = (docId: string): string | undefined => {
  return flowFileMapping[docId];
};

export const clearFlowFileMappings = () => {
  flowFileMapping = {};
};

export const useSelectNextMessages = () => {
  const { data: flowDetail, loading } = useFetchFlow();
  const reference = flowDetail.dsl.reference;
  const {
    derivedMessages,
    ref,
    addNewestQuestion,
    addNewestAnswer,
    removeLatestMessage,
    removeMessageById,
    removeMessagesAfterCurrentMessage,
  } = useSelectDerivedMessages();

  return {
    reference,
    loading,
    derivedMessages,
    ref,
    addNewestQuestion,
    addNewestAnswer,
    removeLatestMessage,
    removeMessageById,
    removeMessagesAfterCurrentMessage,
  };
};

export const useSendNextMessage = () => {
  const {
    reference,
    loading,
    derivedMessages,
    ref,
    addNewestQuestion,
    addNewestAnswer,
    removeLatestMessage,
  } = useSelectNextMessages();
  const { id: flowId } = useParams();
  const { handleInputChange, value, setValue } = useHandleMessageInputChange();
  const { refetch } = useFetchFlow();

  const { send, answer, done } = useSendMessageWithSse(api.runCanvas);

  const sendMessage = useCallback(
    async ({
      message,
      documentIds = [],
    }: {
      message: Message;
      documentIds?: string[];
    }) => {
      const params: Record<string, unknown> = {
        id: flowId,
      };
      if (message.content) {
        params.message = message.content;
        params.message_id = message.id;
      }
      if (documentIds && documentIds.length > 0) {
        params.document_ids = documentIds;
      }
      const res = await send(params);

      if (receiveMessageError(res)) {
        antMessage.error(res?.data?.message);
        // cancel loading
        setValue(message.content);
        removeLatestMessage();
      } else {
        refetch(); // pull the message list after sending the message successfully
      }
    },
    [flowId, send, setValue, removeLatestMessage, refetch],
  );

  const handleSendMessage = useCallback(
    async (message: Message, documentIds?: string[]) => {
      sendMessage({ message, documentIds });
    },
    [sendMessage],
  );

  useEffect(() => {
    if (answer.answer) {
      addNewestAnswer(answer);
    }
  }, [answer, addNewestAnswer]);

  const handlePressEnter = useCallback(
    (documentIds: string[] = [], fileNames: string[] = []) => {
      if (trim(value) === '' && documentIds.length === 0) return;
      const id = uuid();

      const fakeDocIds = fileNames.map(() => `flow_file_${uuid()}`);

      // Store file name mappings
      fakeDocIds.forEach((docId, index) => {
        if (fileNames[index]) {
          addFileMapping(docId, fileNames[index]);
        }
      });

      if (done) {
        setValue('');
        handleSendMessage(
          { id, content: value.trim(), role: MessageType.User },
          documentIds,
        );
      }

      addNewestQuestion({
        content: value,
        id,
        role: MessageType.User,
        doc_ids: fakeDocIds,
      });
    },
    [addNewestQuestion, handleSendMessage, done, setValue, value],
  );

  const createConversationBeforeUploadDocument = useCallback(
    async (fileName: string) => {
      return { code: 0, data: { id: `flow_temp_${uuid()}` } };
    },
    [],
  );

  const fetchPrologue = useCallback(async () => {
    // fetch prologue
    const sendRet = await send({ id: flowId });
    if (receiveMessageError(sendRet)) {
      message.error(sendRet?.data?.message);
    }
  }, [flowId, send]);

  useEffect(() => {
    fetchPrologue();
  }, [fetchPrologue]);

  return {
    handlePressEnter,
    handleInputChange,
    value,
    sendLoading: !done,
    reference,
    loading,
    derivedMessages,
    ref,
    conversationId: '', // Flow chat doesn't need conversationId
    createConversationBeforeUploadDocument,
  };
};
