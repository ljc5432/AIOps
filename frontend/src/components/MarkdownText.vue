<script setup lang="ts">
/**
 * 轻量 Markdown 渲染（仅助手回答使用）：标题、有序/无序列表、代码块、行内代码、加粗、引用编号。
 * 先转义 HTML 再拼接受控标签，不引入第三方依赖，也不接受模型输出的原始 HTML。
 */
import { computed } from 'vue'

const props = defineProps<{ text: string }>()

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function inline(s: string): string {
  let out = escapeHtml(s)
  out = out.replace(/`([^`]+)`/g, '<code>$1</code>')
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  out = out.replace(/\[(\d+)\]/g, '<span class="cite">[$1]</span>')
  return out
}

const html = computed(() => {
  const out: string[] = []
  let list: 'ul' | 'ol' | null = null
  let inCode = false
  const codeLines: string[] = []

  const closeList = () => {
    if (list) {
      out.push(`</${list}>`)
      list = null
    }
  }

  for (const raw of props.text.split('\n')) {
    const line = raw.replace(/\s+$/, '')
    if (line.trim().startsWith('```')) {
      if (inCode) {
        out.push(`<pre><code>${escapeHtml(codeLines.join('\n'))}</code></pre>`)
        codeLines.length = 0
        inCode = false
      } else {
        closeList()
        inCode = true
      }
      continue
    }
    if (inCode) {
      codeLines.push(raw)
      continue
    }
    if (!line.trim()) {
      closeList()
      continue
    }

    const heading = /^(#{1,6})\s+(.*)$/.exec(line)
    if (heading) {
      closeList()
      const tag = heading[1].length <= 2 ? 'h4' : 'h5'
      out.push(`<${tag}>${inline(heading[2])}</${tag}>`)
      continue
    }
    const ul = /^[-*]\s+(.*)$/.exec(line)
    if (ul) {
      if (list !== 'ul') {
        closeList()
        out.push('<ul>')
        list = 'ul'
      }
      out.push(`<li>${inline(ul[1])}</li>`)
      continue
    }
    const ol = /^(\d+)[.、)]\s+(.*)$/.exec(line)
    if (ol) {
      if (list !== 'ol') {
        closeList()
        out.push('<ol>')
        list = 'ol'
      }
      out.push(`<li>${inline(ol[2])}</li>`)
      continue
    }
    closeList()
    out.push(`<p>${inline(line)}</p>`)
  }
  if (inCode && codeLines.length) {
    out.push(`<pre><code>${escapeHtml(codeLines.join('\n'))}</code></pre>`)
  }
  closeList()
  return out.join('')
})
</script>

<template>
  <div class="md" v-html="html"></div>
</template>

<style scoped>
.md {
  font-size: 14px;
  line-height: 1.7;
  word-break: break-word;
}
.md :deep(p) {
  margin: 0 0 8px;
}
.md :deep(p:last-child) {
  margin-bottom: 0;
}
.md :deep(h4),
.md :deep(h5) {
  margin: 12px 0 6px;
  font-size: 15px;
  font-weight: 600;
  /* 继承气泡正文色，避免在深色主题下写死深色标题 */
  color: inherit;
}
.md :deep(h4:first-child),
.md :deep(h5:first-child) {
  margin-top: 0;
}
.md :deep(ul),
.md :deep(ol) {
  margin: 0 0 8px;
  padding-left: 22px;
}
.md :deep(li) {
  margin: 2px 0;
}
.md :deep(code) {
  /* 深色主题下的行内代码底色，避免白底白字 */
  background: rgba(148, 163, 184, 0.18);
  color: inherit;
  border-radius: 4px;
  padding: 1px 5px;
  font-size: 13px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.md :deep(pre) {
  margin: 0 0 8px;
  overflow-x: auto;
}
.md :deep(pre code) {
  background: transparent;
  padding: 0;
  font-size: 13px;
  line-height: 1.6;
}
.md :deep(strong) {
  font-weight: 600;
}
.md :deep(.cite) {
  color: var(--accent-cyan, #22d3ee);
  font-weight: 600;
  font-size: 12px;
}
</style>
