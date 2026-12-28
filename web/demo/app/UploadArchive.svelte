<!-- Takes the place of the upload, so that nobody sends a real archive to a demo. -->
<script lang="ts">
    import { language } from '#lib/i18n/language.ts';
</script>

<p class="py-4 text-sm text-muted-foreground">
    {language() === 'ru'
        ? 'В демо загрузка отключена. На своём сайте здесь можно отправить ZIP-файл от VK.'
        : 'Uploads are turned off in the demo. On your own site, you can send the ZIP file from VK here.'}
</p>
