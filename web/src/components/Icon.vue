<script setup>
defineProps({ name: String });
const paths = {
  chevron: "M9 5l7 7-7 7",
  edit: "M4 16l12-12a2 2 0 0 1 3 0l1 1a2 2 0 0 1 0 3L8 20l-5 1z M14 6l4 4",
  trash: "M3 6h18 M9 6V3h6v3 M6 6l1 15h10l1-15 M10 10v7 M14 10v7",
  up: "M12 20V4 M5 11l7-7 7 7",
  down: "M12 4v16 M5 13l7 7 7-7",
  backup: "M3 11a9 9 0 1 1 2 7 M3 5v6h6 M12 7v5l3 2",
  upload: "M4 15v5h16v-5 M12 15V3 M7 8l5-5 5 5",
  download: "M4 15v5h16v-5 M12 3v12 M7 10l5 5 5-5",
  database: "M4 6a8 3 0 1 1 16 0 8 3 0 1 1-16 0 M4 6v12a8 3 0 0 0 16 0V6 M4 12a8 3 0 0 0 16 0",
  plus: "M5 12h14 M12 5v14",
  arrowRight: "M3 12h18 M15 6l6 6-6 6",
  package: "M3 7l9-5 9 5v10l-9 5-9-5z M3 7l9 5 9-5 M12 12v10 M7.5 4.5l9 5V13",
  search: "M10.5 3a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15 M16 16l5 5",
  menu: "M4 6h16 M4 12h16 M4 18h16",
  overview: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  agents: "M12 3v3 M8 3h8 M5 6h14a2 2 0 0 1 2 2v11H3V8a2 2 0 0 1 2-2 M8 11v2 M16 11v2 M8 16h8",
  orchestrations: "M4 5h5v5H4z M15 4h5v5h-5z M10 15h5v5h-5z M9 7h6 M17 9v3l-4 3 M7 10v3l4 2",
  endpoints: "M4 12h12 M12 7l5 5-5 5 M4 5v14 M20 5v14",
  playground: "M4 5h16v12H8l-4 4z M8 9h8 M8 13h5",
  resources: "m12 3 9 5-9 5-9-5z M3 12l9 5 9-5 M3 16l9 5 9-5",
  extensions: "M8 3v5H3 M16 3v5h5 M8 21v-5H3 M16 21v-5h5 M8 8h8v8H8z",
  operations: "M3 12h4l3-8 4 16 3-8h4",
  topology: "M9 3h6v6H9z M3 16h6v5H3z M15 16h6v5h-6z M12 9v4 M6 16v-3h12v3",
  system: "M4 6h16 M4 12h16 M4 18h16 M8 3v6 M16 9v6 M10 15v6",
  config: "m8 5-6 7 6 7 M16 5l6 7-6 7 M14 3l-4 18",
  diagnostics: "M3 12h4l3-8 4 16 3-8h4",
  developer: "M4 5h16v14H4z M8 9l-2 3 2 3 M16 9l2 3-2 3 M14 7l-4 10",
  bell: "M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9 M10 21h4",
  lock: "M7 10V7a5 5 0 0 1 10 0v3 M5 10h14v11H5z M12 14v3",
};
</script>
<template>
  <svg
    class="icon"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.5"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <path :d="paths[name] || paths.resources" />
  </svg>
</template>
