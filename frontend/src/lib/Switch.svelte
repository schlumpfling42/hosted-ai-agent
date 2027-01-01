<!-- A setting that is on or off. -->
<script lang="ts">
  type Props = {
    label: string;
    hint: string;
    checked: boolean;
    disabled?: boolean;
    change: (on: boolean) => unknown;
  };
  let { label, hint, checked, disabled = false, change }: Props = $props();
</script>

<label>
  <input
    type="checkbox"
    role="switch"
    {checked}
    {disabled}
    onchange={async ({ currentTarget }) => {
      await change(currentTarget.checked);
      currentTarget.checked = checked; // It may not have worked.
    }}
  />
  <span>
    <strong>{label}</strong>
    <span class="hint">{hint}</span>
  </span>
</label>

<style>
  label {
    display: flex;
    align-items: start;
    gap: 0.8rem;
    padding: 0.8rem 1rem;
    line-height: 1.4;
    cursor: pointer;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 16px;
  }
  input {
    flex: none;
    width: 1.2rem;
    height: 1.2rem;
    margin: 0.1rem 0 0;
    accent-color: var(--accent);
  }
  strong {
    display: block;
    font-weight: 600;
  }
</style>
