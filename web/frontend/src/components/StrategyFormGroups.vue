<script setup lang="ts">
import { NCollapse, NCollapseItem, NDynamicTags, NFormItem, NInput, NInputNumber, NSwitch } from "naive-ui";
import { STRATEGY_FIELD_GROUPS } from "../config/strategyFormFields";

const model = defineModel<Record<string, unknown>>({ required: true });

function symList(): string[] {
  const v = model.value.symbols;
  if (Array.isArray(v)) return v.map((x) => String(x));
  return [];
}

function setSymList(tags: string[]) {
  model.value.symbols = tags.length ? tags : undefined;
}

function numVal(key: string): number | null {
  const v = model.value[key];
  if (v === null || v === undefined || v === "") return null;
  if (typeof v === "number" && !Number.isNaN(v)) return v;
  const n = Number(v);
  return Number.isNaN(n) ? null : n;
}

function setNum(key: string, v: number | null) {
  if (v === null) {
    delete model.value[key];
    return;
  }
  model.value[key] = v;
}

function strVal(key: string): string {
  const v = model.value[key];
  return v === undefined || v === null ? "" : String(v);
}

function setStr(key: string, v: string) {
  if (!v.trim()) delete model.value[key];
  else model.value[key] = v;
}

function boolVal(key: string): boolean {
  return !!model.value[key];
}

function setBool(key: string, v: boolean) {
  model.value[key] = v;
}
</script>

<template>
  <n-collapse :default-expanded-names="['g0', 'g1', 'g2', 'g3', 'g4']">
    <n-collapse-item
      v-for="(g, gi) in STRATEGY_FIELD_GROUPS"
      :key="g.title"
      :title="g.title"
      :name="'g' + gi"
    >
      <template v-for="f in g.fields" :key="f.key">
        <n-form-item v-if="f.kind === 'symbols'" :label="f.label">
          <n-dynamic-tags :value="symList()" @update:value="setSymList" />
        </n-form-item>
        <n-form-item v-else-if="f.kind === 'bool'" :label="f.label">
          <n-switch :value="boolVal(f.key)" @update:value="(v: boolean) => setBool(f.key, v)" />
        </n-form-item>
        <n-form-item v-else-if="f.kind === 'str'" :label="f.label">
          <n-input
            :value="strVal(f.key)"
            placeholder="默认走代码预设"
            style="max-width: 280px"
            @update:value="(v: string) => setStr(f.key, v)"
          />
        </n-form-item>
        <n-form-item v-else-if="f.kind === 'opt_int'" :label="f.label">
          <n-input-number
            :value="numVal(f.key)"
            :min="f.min ?? 0"
            :step="1"
            placeholder="不限制"
            clearable
            style="min-width: 200px"
            @update:value="(v: number | null) => setNum(f.key, v)"
          />
        </n-form-item>
        <n-form-item v-else-if="f.kind === 'int'" :label="f.label">
          <n-input-number
            :value="numVal(f.key)"
            :min="f.min"
            :max="f.max"
            :step="f.step ?? 1"
            clearable
            style="min-width: 200px"
            @update:value="(v: number | null) => setNum(f.key, v)"
          />
        </n-form-item>
        <n-form-item v-else-if="f.kind === 'float'" :label="f.label">
          <n-input-number
            :value="numVal(f.key)"
            :min="f.min"
            :max="f.max"
            :step="f.step ?? 0.1"
            clearable
            style="min-width: 200px"
            @update:value="(v: number | null) => setNum(f.key, v)"
          />
        </n-form-item>
      </template>
    </n-collapse-item>
  </n-collapse>
</template>
