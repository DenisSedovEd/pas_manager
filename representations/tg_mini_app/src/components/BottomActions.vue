<script setup>
defineProps({
  primaryLabel: {type: String, required: true},
  secondaryLabel: {type: String, default: ''},
  loading: {type: Boolean, default: false},
})

defineEmits(['primary', 'secondary'])
</script>

<template>
  <Teleport defer to="#mini-app-actions">
    <div class="bottom-actions">
      <button
        v-if="secondaryLabel"
        type="button"
        class="danger-action"
        :disabled="loading"
        @click="$emit('secondary')"
      >{{ secondaryLabel }}</button>
      <button
        type="button"
        :disabled="loading"
        :aria-busy="loading"
        @click="$emit('primary')"
      >
        {{ primaryLabel }}<span v-if="loading" class="progress" aria-hidden="true"></span>
      </button>
    </div>
  </Teleport>
</template>

<style scoped>
.bottom-actions {
  display: flex;
  gap: 8px;
  padding: 8px clamp(8px, 4vw, 24px);
}

.bottom-actions button {
  flex: 1;
  min-width: 0;
  min-height: 48px;
  padding: 8px;
  border: none;
  border-radius: 24px;
  background: var(--tg-theme-button-color, #248bcf);
  color: var(--tg-theme-button-text-color, #fff);
  font: inherit;
  font-weight: 600;
  overflow-wrap: anywhere;
  cursor: pointer;
}

.bottom-actions .danger-action {
  background: #ff3b30;
  color: #fff;
}

.bottom-actions button:disabled {
  opacity: 0.65;
  cursor: default;
}

.progress {
  display: inline-block;
  width: 0.8em;
  height: 0.8em;
  margin-left: 0.5em;
  border: 2px solid currentColor;
  border-right-color: transparent;
  border-radius: 50%;
  animation: spin 1s linear infinite;
}
</style>
