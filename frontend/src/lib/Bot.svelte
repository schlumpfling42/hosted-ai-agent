<!-- The agent's face. It shows what the agent is doing, and can look at a point on the page. -->
<script lang="ts">
  import type { Mood } from "./chat.svelte.ts";

  type Props = { mood?: Mood; size?: number; follow?: boolean };
  let { mood = "idle", size = 32, follow = false }: Props = $props();

  let svg: SVGElement;
  let look = $state({ x: 0, y: 0 });

  function onpointermove(event: PointerEvent) {
    if (!follow || event.pointerType === "touch") return;
    const box = svg.getBoundingClientRect();
    const x = event.clientX - box.x - box.width / 2;
    const y = event.clientY - box.y - box.height / 2;
    const far = Math.hypot(x, y) || 1;
    const reach = Math.min(1, far / 160);
    look = { x: (x / far) * 3 * reach, y: (y / far) * 2.4 * reach };
  }
</script>

<svelte:window {onpointermove} />

<svg bind:this={svg} class={mood} width={size} height={size} viewBox="0 0 48 48" aria-hidden="true">
  <g class="body">
    <path class="antenna" d="M24 10V5.500" />
    <circle class="light" cx="24" cy="4.500" r="2.500" />
    <path
      class="head"
      d="M14 10h20a9 9 0 0 1 9 9v10a9 9 0 0 1-9 9H22l-9 7v-7.100A9 9 0 0 1 5 29V19a9 9 0 0 1 9-9z"
    />
    <g class="look" style:transform="translate({look.x}px, {look.y}px)">
      <g class="eyes">
        <rect x="14.500" y="19" width="5" height="9" rx="2.500" />
        <rect x="28.500" y="19" width="5" height="9" rx="2.500" />
      </g>
      <path class="smile" d="M14 25.500q3-5 6 0M28 25.500q3-5 6 0" />
    </g>
  </g>
</svg>

<style>
  svg {
    flex: none;
    overflow: visible;
  }
  .head {
    fill: var(--accent);
  }
  .antenna {
    stroke: var(--accent);
    stroke-width: 2.5;
  }
  .light {
    fill: var(--warm);
    transform-origin: 24px 4.5px;
  }
  .eyes {
    fill: var(--on-accent);
    transform-origin: 24px 23.5px;
    animation: blink 5.5s infinite;
  }
  .look {
    transition: transform 0.15s ease-out;
  }
  .smile {
    fill: none;
    stroke: var(--on-accent);
    stroke-width: 2.6;
    stroke-linecap: round;
    opacity: 0;
  }
  .body {
    transform-origin: 24px 40px;
  }

  .thinking .eyes {
    animation: ponder 2.8s ease-in-out infinite;
  }
  .writing .eyes {
    animation: scan 1.4s ease-in-out infinite;
  }
  .working .body {
    animation: bob 0.7s ease-in-out infinite;
  }
  .working .eyes {
    animation: squint 2.1s ease-in-out infinite;
  }
  :is(.thinking, .working, .writing) .light {
    animation: signal 1.1s ease-in-out infinite;
  }
  .happy .body {
    animation: hop 0.6s cubic-bezier(0.3, 1.6, 0.6, 1);
  }
  .happy .eyes {
    opacity: 0;
  }
  .happy .smile {
    opacity: 1;
  }

  @keyframes blink {
    0%,
    94%,
    100% {
      transform: scaleY(1);
    }
    97% {
      transform: scaleY(0.1);
    }
  }
  @keyframes ponder {
    0%,
    100% {
      transform: translate(-3px, -4px);
    }
    45% {
      transform: translate(3px, -4px);
    }
    55% {
      transform: translate(3px, -4px) scaleY(0.1);
    }
    65% {
      transform: translate(3px, -4px);
    }
  }
  @keyframes scan {
    0%,
    100% {
      transform: translate(-3px, 3px) scaleY(0.75);
    }
    80% {
      transform: translate(3px, 3px) scaleY(0.75);
    }
  }
  @keyframes squint {
    0%,
    100% {
      transform: translateX(-2px) scaleY(0.5);
    }
    50% {
      transform: translateX(2px) scaleY(0.5);
    }
  }
  @keyframes bob {
    50% {
      transform: translateY(-2px) rotate(2deg);
    }
  }
  @keyframes signal {
    50% {
      transform: scale(1.6);
      opacity: 0.45;
    }
  }
  @keyframes hop {
    40% {
      transform: translateY(-7px) scale(0.96, 1.05);
    }
  }
</style>
