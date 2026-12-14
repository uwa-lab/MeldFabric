<script setup>
import { computed, ref, shallowRef, watch } from "vue";
import { useRouter } from "vue-router";
import { api } from "../api.js";
import { listPath } from "../router.js";
import { importSkills, load, state } from "../store.js";
import ChoiceControl from "../components/ChoiceControl.vue";
import Icon from "../components/Icon.vue";
import SearchField from "../components/SearchField.vue";
import SettingRow from "../components/SettingRow.vue";

const router = useRouter();
const libraryPath = listPath("skill_sources");
const mode = ref("local");
const path = ref("");
const fileInput = ref(null);
const files = shallowRef([]);
const checking = ref(false);
const candidates = ref([]);
const errors = ref([]);
const search = ref("");
const selected = ref(new Set());
const reviewing = computed(() => candidates.value.length > 0);
const hasSource = computed(() =>
  mode.value === "local" ? !!path.value.trim() : !!files.value.length,
);
const selectedItems = computed(() =>
  candidates.value.filter((item) => selected.value.has(item.id)),
);
const selectedNames = computed(() => new Set(selectedItems.value.map((item) => item.name)));
const matches = computed(() => {
  const query = search.value.trim().toLowerCase();
  return candidates.value.filter((item) => item.name.toLowerCase().includes(query));
});
const selectableMatches = computed(() => matches.value.filter(canSelect));
const selectedMatchCount = computed(
  () => selectableMatches.value.filter((item) => selected.value.has(item.id)).length,
);

watch([mode, path, files], () => {
  errors.value = [];
});

function canSelect(item) {
  return !item.registered && (selected.value.has(item.id) || !selectedNames.value.has(item.name));
}

function selectMatches(checked) {
  const names = new Set(selectedNames.value);
  for (const item of selectableMatches.value) {
    if (!checked) {
      selected.value.delete(item.id);
    } else if (!names.has(item.name)) {
      selected.value.add(item.id);
      names.add(item.name);
    }
  }
}

function resetPreview() {
  candidates.value = [];
  selected.value.clear();
  search.value = "";
  errors.value = [];
}

function importForm(items) {
  const form = new FormData();
  if (mode.value === "local") {
    form.set("path", path.value.trim());
  } else {
    const uploads = items
      ? [...new Set(items.map((item) => item.file_index))].map((index) => files.value[index])
      : files.value;
    for (const file of uploads) form.append("files", file);
  }
  for (const item of items || []) form.append("selected", item.id);
  return form;
}

async function scan() {
  if (!hasSource.value || checking.value) return;
  checking.value = true;
  resetPreview();
  try {
    const result = await api("/admin/resources/skill-sources/import-preview", {
      method: "POST",
      body: importForm(),
    });
    candidates.value = result.items;
    errors.value =
      result.items.length || result.errors.length ? result.errors : ["没有发现可导入的 Skill。"];
  } catch (error) {
    errors.value = [error.message];
  } finally {
    checking.value = false;
  }
}

async function save() {
  if (!selectedItems.value.length || state.saving) return;
  try {
    const saved = await importSkills(importForm(selectedItems.value));
    if (saved) await router.replace(libraryPath);
  } catch (error) {
    errors.value = [error.message];
    if (error.status === 409) await load().catch(() => {});
  }
}
</script>

<template>
  <div class="entity-editor-page">
    <header class="editor-heading">
      <RouterLink class="back-link" :to="libraryPath">← 返回 Skill 列表</RouterLink>
      <div class="editor-title-row">
        <div>
          <p class="eyebrow">{{ reviewing ? "2 / 2 · 勾选 Skill" : "1 / 2 · 选择来源" }}</p>
          <h1>添加 Skill</h1>
        </div>
      </div>
    </header>
    <form
      class="workspace-card stacked-fields"
      novalidate
      @submit.prevent="reviewing ? save() : scan()"
    >
      <template v-if="!reviewing">
        <ChoiceControl
          v-model="mode"
          :options="[
            { value: 'local', label: '本地导入' },
            { value: 'upload', label: '上传导入' },
          ]"
          :disabled="checking"
          aria-label="导入方式"
        />
        <SettingRow
          v-if="mode === 'local'"
          title="服务器路径"
          description="相对路径基于 state_dir。支持 Skill 目录和 .md 文件。"
          required
        >
          <input
            v-model="path"
            class="field control-wide"
            placeholder="./skills"
            :disabled="checking"
            required
          />
        </SettingRow>
        <SettingRow
          v-else
          title="Skill 文件"
          description="可多选 .md 和 ZIP，上传总计最多 10 MiB。"
          required
        >
          <input
            ref="fileInput"
            type="file"
            multiple
            accept=".md,.zip"
            aria-label="Skill 文件"
            hidden
            :disabled="checking"
            @change="files = Array.from($event.target.files)"
          />
          <div class="button-row">
            <UiButton variant="secondary" :disabled="checking" @click="fileInput.click()"
              >选择文件</UiButton
            >
            <UiDescription v-if="files.length">{{
              files.length === 1 ? files[0].name : `已选 ${files.length} 个文件`
            }}</UiDescription>
          </div>
        </SettingRow>
      </template>
      <section v-else aria-label="候选 Skill">
        <div class="directory-toolbar">
          <SearchField v-model="search" placeholder="搜索 Skill…" aria-label="搜索候选 Skill" />
          <label class="button-row">
            <input
              type="checkbox"
              :checked="
                selectableMatches.length > 0 && selectedMatchCount === selectableMatches.length
              "
              :indeterminate.prop="
                selectedMatchCount > 0 && selectedMatchCount < selectableMatches.length
              "
              :disabled="state.saving || !selectableMatches.length"
              @change="selectMatches($event.target.checked)"
            />
            全选
          </label>
          <span>{{ matches.length }} 个结果</span>
        </div>
        <div v-if="matches.length" class="entity-list">
          <article v-for="item in matches" :key="item.id" class="entity-row">
            <label class="entity-open">
              <input
                type="checkbox"
                :aria-label="`选择 ${item.name}`"
                :checked="selected.has(item.id)"
                :disabled="state.saving || !canSelect(item)"
                @change="$event.target.checked ? selected.add(item.id) : selected.delete(item.id)"
              />
              <span class="entity-symbol"><Icon name="resources" /></span>
              <span class="entity-main">
                <strong>{{ item.name }}</strong>
                <small :title="item.description">{{ item.description }}</small>
                <small :title="item.origin">{{ item.origin }}</small>
              </span>
            </label>
            <span v-if="item.registered" class="entity-status">已导入</span>
          </article>
        </div>
        <div v-else class="empty-state compact">没有匹配的 Skill。</div>
      </section>
      <div v-if="errors.length" class="inline-errors" role="alert">
        <p v-for="error in errors" :key="error">{{ error }}</p>
      </div>
      <footer class="directory-toolbar">
        <div class="button-row">
          <UiButton
            v-if="reviewing"
            variant="secondary"
            :disabled="state.saving"
            @click="resetPreview"
          >
            上一步
          </UiButton>
          <UiButton
            variant="primary"
            type="submit"
            :disabled="reviewing ? selected.size === 0 : !hasSource"
            :busy="checking || state.saving"
          >
            {{ reviewing ? "导入" : "下一步" }}
          </UiButton>
        </div>
      </footer>
    </form>
  </div>
</template>
