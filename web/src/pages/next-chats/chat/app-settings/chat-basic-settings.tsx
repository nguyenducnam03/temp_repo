'use client';

import { FileUploader } from '@/components/file-uploader';
import { KnowledgeBaseFormField } from '@/components/knowledge-base-item';
import { SwitchFormField } from '@/components/switch-fom-field';
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { useValidateKbPermissions } from '@/hooks/chat-hooks';
import { useTranslate } from '@/hooks/common-hooks';
import { Radio } from 'antd';
import { useFormContext } from 'react-hook-form';
import { Subhead } from './subhead';

export default function ChatBasicSetting() {
  const { t } = useTranslate('chat');
  const form = useFormContext();
  const { validateKbPermissions, showKbPermissionWarning } =
    useValidateKbPermissions();

  return (
    <section>
      <Subhead>Basic settings</Subhead>
      <div className="space-y-8">
        <FormField
          control={form.control}
          name={'icon'}
          render={({ field }) => (
            <div className="space-y-6">
              <FormItem className="w-full">
                <FormLabel>{t('assistantAvatar')}</FormLabel>
                <FormControl>
                  <FileUploader
                    value={field.value}
                    onValueChange={field.onChange}
                    maxFileCount={1}
                    maxSize={4 * 1024 * 1024}
                    // progresses={progresses}
                    // pass the onUpload function here for direct upload
                    // onUpload={uploadFiles}
                    // disabled={isUploading}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            </div>
          )}
        />
        <FormField
          control={form.control}
          name="name"
          render={({ field }) => (
            <FormItem>
              <FormLabel>{t('assistantName')}</FormLabel>
              <FormControl>
                <Input {...field}></Input>
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="description"
          render={({ field }) => (
            <FormItem>
              <FormLabel>{t('description')}</FormLabel>
              <FormControl>
                <Input {...field}></Input>
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name={'prompt_config.empty_response'}
          render={({ field }) => (
            <FormItem>
              <FormLabel>{t('emptyResponse')}</FormLabel>
              <FormControl>
                <Input {...field}></Input>
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name={'prompt_config.prologue'}
          render={({ field }) => (
            <FormItem>
              <FormLabel>{t('setAnOpener')}</FormLabel>
              <FormControl>
                <Input {...field}></Input>
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <SwitchFormField
          name={'prompt_config.quote'}
          label={t('quote')}
        ></SwitchFormField>
        <SwitchFormField
          name={'prompt_config.keyword'}
          label={t('keyword')}
        ></SwitchFormField>
        <SwitchFormField
          name={'prompt_config.tts'}
          label={t('tts')}
        ></SwitchFormField>
        <KnowledgeBaseFormField></KnowledgeBaseFormField>
        <FormField
          control={form.control}
          name="permission"
          render={({ field }) => (
            <FormItem className="space-y-3">
              <FormLabel>
                {t('permissions', { keyPrefix: 'knowledgeConfiguration' })}
              </FormLabel>
              <FormControl>
                <Radio.Group
                  onChange={async (e) => {
                    const permission = e.target.value;
                    const kbIds = form.getValues('kb_ids') || [];

                    if (permission === 'team' && kbIds.length > 0) {
                      const validation = await validateKbPermissions(
                        permission,
                        kbIds,
                      );
                      if (!validation.valid && validation.private_kbs) {
                        showKbPermissionWarning(validation.private_kbs);
                        // Don't change the field value if validation fails
                        return;
                      }
                    }
                    field.onChange(permission);
                  }}
                  value={field.value}
                  className="flex flex-col space-y-1"
                >
                  <Radio value="me">
                    {t('me', { keyPrefix: 'knowledgeConfiguration' })}
                  </Radio>
                  <Radio value="team">
                    {t('team', { keyPrefix: 'knowledgeConfiguration' })}
                  </Radio>
                </Radio.Group>
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
      </div>
    </section>
  );
}
