import styles from '../styles/ui.module.css'

export interface LibraryIndexItemProps {
  readonly href: string
  readonly label: string
  readonly current?: boolean
  readonly disabled?: boolean
}

/** 232 px library index row: 44 px target, tint on hover, 2 px current marker. */
export function LibraryIndexItem({ href, label, current = false, disabled = false }: LibraryIndexItemProps) {
  return (
    <a
      className={styles.indexItem}
      href={href}
      aria-current={current ? 'page' : undefined}
      aria-disabled={disabled || undefined}
      tabIndex={disabled ? -1 : undefined}
    >
      {label}
    </a>
  )
}
