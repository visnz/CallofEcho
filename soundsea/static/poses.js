import * as THREE from "three";
import { GLTFLoader } from "/static/vendor/three/examples/jsm/loaders/GLTFLoader.js";
import { OrbitControls } from "/static/vendor/three/examples/jsm/controls/OrbitControls.js";
import { clone as cloneSkinned } from "/static/vendor/three/examples/jsm/utils/SkeletonUtils.js";

const library = document.querySelector("[data-pose-library]");
const viewport = document.querySelector("[data-pose-canvas]");

if (library && viewport && viewport.dataset.ready === "1") {
  const scene = new THREE.Scene();
  scene.background = new THREE.Color("#edf3f2");
  const camera = new THREE.PerspectiveCamera(34, 1, 0.01, 100);
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  viewport.append(renderer.domElement);

  const orbit = new OrbitControls(camera, renderer.domElement);
  orbit.enableDamping = true;
  orbit.minDistance = 0.5;
  orbit.maxDistance = 12;
  scene.add(new THREE.HemisphereLight(0xffffff, 0x747c83, 2.2));
  const keyLight = new THREE.DirectionalLight(0xffffff, 2.5);
  keyLight.position.set(-3, 5, 4);
  scene.add(keyLight);

  const loader = new GLTFLoader();
  const stage = viewport.closest(".pose-stage");
  const title = stage.querySelector("[data-pose-title]");
  const status = stage.querySelector("[data-pose-status]");
  const empty = viewport.querySelector("[data-pose-empty]");
  const controlsBar = stage.querySelector("[data-pose-controls]");
  const clipSelect = controlsBar.querySelector("[data-pose-clip]");
  const bonesLabel = stage.querySelector("[data-pose-bones]");
  let bodyTemplate = null;
  let activeModel = null;
  let mixer = null;
  let activeAction = null;
  let requestId = 0;

  new ResizeObserver(([entry]) => {
    const { width, height } = entry.contentRect;
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  }).observe(viewport);

  const normalizeBoneName = (name) => name.replace(/^mixamorig:?/i, "")
    .replace(/[^a-z0-9]/gi, "").toLowerCase();

  const bonesByName = (root) => {
    const bones = new Map();
    root.traverse((object) => {
      if (object.isBone) bones.set(normalizeBoneName(object.name), object);
    });
    return bones;
  };

  const frameModel = (root) => {
    root.updateMatrixWorld(true);
    const bounds = new THREE.Box3().setFromObject(root);
    const size = bounds.getSize(new THREE.Vector3());
    const center = bounds.getCenter(new THREE.Vector3());
    root.position.sub(center);
    const radius = Math.max(size.x, size.y, size.z) * 0.5 || 1;
    camera.position.set(radius * 2.35, radius * 1.05, radius * 3.2);
    camera.near = Math.max(radius / 100, 0.01);
    camera.far = radius * 30;
    camera.updateProjectionMatrix();
    orbit.target.set(0, 0, 0);
    orbit.minDistance = radius * 0.75;
    orbit.maxDistance = radius * 9;
    orbit.update();
  };

  const remapClips = (clips, targetBones) => clips.map((clip) => {
    const tracks = [];
    for (const track of clip.tracks) {
      let parsed;
      try {
        parsed = THREE.PropertyBinding.parseTrackName(track.name);
      } catch {
        continue;
      }
      const sourceName = parsed.nodeName || parsed.objectIndex || "";
      const target = targetBones.get(normalizeBoneName(sourceName));
      if (!target || !["position", "quaternion", "scale"].includes(parsed.propertyName)) continue;
      const mapped = track.clone();
      mapped.name = `${target.name}.${parsed.propertyName}`;
      tracks.push(mapped);
    }
    return tracks.length ? new THREE.AnimationClip(clip.name, clip.duration, tracks) : null;
  }).filter(Boolean);

  const applyPose = (sourceRoot, targetRoot) => {
    const sourceBones = bonesByName(sourceRoot);
    const targetBones = bonesByName(targetRoot);
    for (const [name, source] of sourceBones) {
      const target = targetBones.get(name);
      if (!target) continue;
      target.position.copy(source.position);
      target.quaternion.copy(source.quaternion);
      target.scale.copy(source.scale);
    }
    targetRoot.updateMatrixWorld(true);
  };

  const disposeLoadedScene = (root) => root.traverse((object) => {
    object.geometry?.dispose();
    for (const material of (Array.isArray(object.material) ? object.material : [object.material])) {
      if (!material) continue;
      for (const value of Object.values(material)) {
        if (value?.isTexture) value.dispose();
      }
      material.dispose();
    }
  });

  const playClip = () => {
    if (!mixer || !clipSelect.options.length) return;
    activeAction?.stop();
    activeAction = mixer.clipAction(mixer._poseClips[Number(clipSelect.value)]);
    activeAction.reset().play();
  };

  const loadModel = async (card, label) => {
    const currentRequest = ++requestId;
    status.textContent = "载入素体与姿态…";
    empty.hidden = false;
    empty.textContent = "载入素体与姿态…";
    try {
      if (!bodyTemplate) {
        const body = await loader.loadAsync(viewport.dataset.bodyUrl);
        bodyTemplate = body.scene;
      }
      const target = cloneSkinned(bodyTemplate);
      let clips = [];
      let mappingWarning = false;
      if (card && !card.classList.contains("is-sample")) {
        const pose = await loader.loadAsync(card.dataset.modelUrl);
        clips = remapClips(pose.animations, bonesByName(target));
        applyPose(pose.scene, target);
        if (!clips.length && pose.animations.length) {
          mappingWarning = true;
        }
        disposeLoadedScene(pose.scene);
      }
      if (currentRequest !== requestId) {
        return;
      }
      if (activeModel) scene.remove(activeModel);
      mixer?.stopAllAction();
      activeModel = target;
      scene.add(activeModel);
      frameModel(activeModel);
      mixer = clips.length ? new THREE.AnimationMixer(activeModel) : null;
      if (mixer) mixer._poseClips = clips;
      activeAction = null;
      clipSelect.replaceChildren(...clips.map((clip, index) => {
        const option = document.createElement("option");
        option.value = String(index);
        option.textContent = clip.name || `动画 ${index + 1}`;
        return option;
      }));
      controlsBar.hidden = !mixer;
      bonesLabel.textContent = `${bonesByName(activeModel).size} 根 Mixamo 骨骼`;
      empty.hidden = true;
      if (mappingWarning) status.textContent = "动画骨骼与素体无法匹配";
      else if (clips.length) status.textContent = `${clips.length} 段动画 · 已套用到共用素体`;
      else status.textContent = "静态姿态 · 已套用到共用素体";
      title.textContent = label;
      document.querySelectorAll("[data-pose-card]").forEach((item) => {
        item.classList.toggle("is-active", item === card);
      });
    } catch (error) {
      status.textContent = "模型载入失败";
      empty.hidden = false;
      empty.textContent = "模型无法载入，请检查 GLB 骨架和权重";
      console.error("Pose preview failed", error);
    }
  };

  controlsBar.querySelector("[data-pose-play]").addEventListener("click", playClip);
  controlsBar.querySelector("[data-pose-stop]").addEventListener("click", () => {
    mixer?.stopAllAction();
    activeAction = null;
  });
  clipSelect.addEventListener("change", playClip);
  library.querySelectorAll("[data-pose-load]").forEach((button) => {
    button.addEventListener("click", () => {
      const card = button.closest("[data-pose-card]");
      loadModel(card, card.dataset.title);
    });
  });

  const selected = [...library.querySelectorAll("[data-pose-card]")]
    .find((card) => card.dataset.id === library.dataset.selected)
    || library.querySelector("[data-pose-card]");
  loadModel(selected || null, selected?.dataset.title || "共用素体");

  const clock = new THREE.Clock();
  const render = () => {
    requestAnimationFrame(render);
    mixer?.update(Math.min(clock.getDelta(), 0.05));
    orbit.update();
    renderer.render(scene, camera);
  };
  render();
}
