import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { cx } from '../lib/cx'

export interface MarkdownProps {
  text: string
  /**
   * Keep the line breaks of the source. The transcripts put one speaker turn per
   * line inside a single Markdown paragraph, and collapsing them into one wall of
   * text is unreadable; the reports are written one sentence per line and are
   * unaffected.
   */
  preserveLines?: boolean
  className?: string
}

/**
 * Renders the meeting documents. GFM is on because the reports are mostly
 * tables, and every element is mapped to the design tokens instead of relying on
 * a typography plugin, so the palette stays the single source of colour.
 */
export function Markdown({ text, preserveLines = false, className }: MarkdownProps) {
  return (
    <div
      className={cx(
        'text-[13px] leading-[1.62] text-written',
        // Headings sit closer to the block they introduce than to the previous
        // one, which is the difference between a document and a list of titles.
        '[&>*:first-child]:mt-0',
        '[&_h1]:mt-6 [&_h1]:mb-2 [&_h1]:text-[15px] [&_h1]:font-semibold [&_h1]:text-heading',
        '[&_h2]:mt-5 [&_h2]:mb-2 [&_h2]:text-[13.5px] [&_h2]:font-semibold [&_h2]:text-heading',
        '[&_h3]:mt-4 [&_h3]:mb-1.5 [&_h3]:text-[13px] [&_h3]:font-semibold [&_h3]:text-heading',
        '[&_p]:my-2',
        '[&_strong]:font-semibold [&_strong]:text-ink',
        '[&_em]:italic',
        '[&_ul]:my-2 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:my-2 [&_ol]:list-decimal [&_ol]:pl-5',
        '[&_li]:my-0.5 [&_li>*]:my-0',
        '[&_blockquote]:my-3 [&_blockquote]:border-l-2 [&_blockquote]:border-line [&_blockquote]:pl-3 [&_blockquote]:text-muted',
        '[&_hr]:my-4 [&_hr]:border-line',
        '[&_a]:text-accent [&_a]:underline [&_a]:decoration-dotted [&_a:hover]:decoration-solid',
        '[&_code]:rounded [&_code]:bg-control [&_code]:px-1 [&_code]:py-0.5 [&_code]:font-mono [&_code]:text-[11.5px] [&_code]:text-ink',
        '[&_pre]:my-3 [&_pre]:overflow-auto [&_pre]:rounded-lg [&_pre]:border [&_pre]:border-line [&_pre]:bg-card [&_pre]:p-3',
        '[&_pre_code]:bg-transparent [&_pre_code]:p-0',
        '[&_table]:my-3 [&_table]:w-full [&_table]:border-collapse [&_table]:text-[12px]',
        '[&_th]:border [&_th]:border-line [&_th]:bg-card [&_th]:px-2 [&_th]:py-1 [&_th]:text-left [&_th]:font-semibold [&_th]:text-ink',
        '[&_td]:border [&_td]:border-line [&_td]:px-2 [&_td]:py-1 [&_td]:align-top',
        preserveLines && '[&_p]:whitespace-pre-wrap',
        className,
      )}
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ children, href }) => (
            <a href={href} target="_blank" rel="noreferrer noopener">
              {children}
            </a>
          ),
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  )
}
