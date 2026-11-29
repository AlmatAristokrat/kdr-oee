import { Suspense, useEffect, useMemo, useRef } from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { ContactShadows, Grid, RoundedBox, Sparkles } from '@react-three/drei'
import * as THREE from 'three'

export type MachineState = 'RUN' | 'STOP' | 'BREAK' | 'NO_SIGNAL' | 'END' | 'IDLE'

const STATE_COLOR: Record<MachineState, string> = {
  RUN: '#8ee75a',
  STOP: '#ff6b45',
  BREAK: '#f2a42a',
  NO_SIGNAL: '#68787a',
  END: '#6fbf83',
  IDLE: '#6fbf83',
}

function CameraRig() {
  const { camera, pointer, size } = useThree()
  const target = useMemo(() => new THREE.Vector3(0, 1.25, 0), [])
  const reduced = useMemo(
    () => window.matchMedia('(prefers-reduced-motion: reduce)').matches,
    [],
  )

  useEffect(() => {
    const narrow = size.width < 680
    camera.position.set(narrow ? 8.3 : 7.5, narrow ? 4.6 : 4.2, narrow ? 9.6 : 8.7)
    if (camera instanceof THREE.PerspectiveCamera) {
      camera.fov = narrow ? 38 : 34
      camera.updateProjectionMatrix()
    }
  }, [camera, size.width])

  useFrame(() => {
    const narrow = size.width < 680
    const strength = reduced ? 0 : 1
    camera.position.x = THREE.MathUtils.lerp(
      camera.position.x,
      (narrow ? 8.3 : 7.5) + pointer.x * 0.38 * strength,
      0.025,
    )
    camera.position.y = THREE.MathUtils.lerp(
      camera.position.y,
      (narrow ? 4.6 : 4.2) + pointer.y * 0.2 * strength,
      0.025,
    )
    camera.lookAt(target)
  })

  return null
}

function OrangeArm({ active }: { active: boolean }) {
  const shoulder = useRef<THREE.Group>(null)
  const elbow = useRef<THREE.Group>(null)
  const wrist = useRef<THREE.Group>(null)

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime()
    const move = active ? 1 : 0.05
    if (shoulder.current) {
      shoulder.current.rotation.y = -0.35 + Math.sin(t * 0.42) * 0.34 * move
      shoulder.current.rotation.z = 0.16 + Math.sin(t * 0.66) * 0.07 * move
    }
    if (elbow.current) {
      elbow.current.rotation.z = 1.02 + Math.sin(t * 0.58 + 0.9) * 0.24 * move
      elbow.current.rotation.y = Math.sin(t * 0.3) * 0.18 * move
    }
    if (wrist.current) {
      wrist.current.rotation.z = -0.82 + Math.sin(t * 0.76 + 2.1) * 0.16 * move
    }
  })

  const orange = '#e88a17'
  const orangeDark = '#a75f0b'
  const joint = '#292218'

  return (
    <group position={[2.15, 0.58, 2.15]} rotation={[0, -0.48, 0]}>
      <mesh position={[0, 0.1, 0]} castShadow>
        <cylinderGeometry args={[0.3, 0.36, 0.26, 20]} />
        <meshStandardMaterial color={joint} metalness={0.7} roughness={0.42} />
      </mesh>
      <mesh position={[0, 0.3, 0]} castShadow>
        <cylinderGeometry args={[0.24, 0.29, 0.22, 20]} />
        <meshStandardMaterial color={orangeDark} metalness={0.6} roughness={0.4} />
      </mesh>

      <group ref={shoulder} position={[0, 0.42, 0]}>
        <mesh castShadow>
          <sphereGeometry args={[0.26, 22, 18]} />
          <meshStandardMaterial color={orange} metalness={0.58} roughness={0.34} />
        </mesh>
        <mesh position={[0, 0.68, 0]} castShadow>
          <cylinderGeometry args={[0.14, 0.18, 1.36, 20]} />
          <meshStandardMaterial color={orange} metalness={0.58} roughness={0.34} />
        </mesh>
        <mesh position={[0, 0.68, 0]} rotation={[0, 0, Math.PI / 2]} castShadow>
          <cylinderGeometry args={[0.155, 0.155, 0.16, 20]} />
          <meshStandardMaterial color={joint} metalness={0.7} roughness={0.4} />
        </mesh>

        <group ref={elbow} position={[0, 1.4, 0]}>
          <mesh castShadow>
            <sphereGeometry args={[0.21, 20, 16]} />
            <meshStandardMaterial color={orangeDark} metalness={0.6} roughness={0.36} />
          </mesh>
          <mesh position={[0, 0.52, 0]} castShadow>
            <cylinderGeometry args={[0.105, 0.14, 1.04, 18]} />
            <meshStandardMaterial color={orange} metalness={0.58} roughness={0.34} />
          </mesh>

          <group ref={wrist} position={[0, 1.06, 0]}>
            <mesh castShadow>
              <sphereGeometry args={[0.13, 18, 14]} />
              <meshStandardMaterial color={joint} metalness={0.72} roughness={0.38} />
            </mesh>
            <mesh position={[0, 0.16, 0]} castShadow>
              <cylinderGeometry args={[0.09, 0.1, 0.28, 16]} />
              <meshStandardMaterial color={orange} metalness={0.58} roughness={0.34} />
            </mesh>
            <mesh position={[0, 0.34, 0]} rotation={[0, 0, Math.PI / 2]} castShadow>
              <boxGeometry args={[0.34, 0.07, 0.08]} />
              <meshStandardMaterial color={orangeDark} metalness={0.6} roughness={0.4} />
            </mesh>
            <mesh position={[-0.13, 0.44, 0]} castShadow>
              <boxGeometry args={[0.055, 0.2, 0.055]} />
              <meshStandardMaterial color={orange} metalness={0.6} roughness={0.36} />
            </mesh>
            <mesh position={[0.13, 0.44, 0]} castShadow>
              <boxGeometry args={[0.055, 0.2, 0.055]} />
              <meshStandardMaterial color={orange} metalness={0.6} roughness={0.36} />
            </mesh>
          </group>
        </group>
      </group>
    </group>
  )
}

function Products({ active }: { active: boolean }) {
  const refs = useRef<(THREE.Group | null)[]>([])
  const count = 7

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime()
    refs.current.forEach((group, index) => {
      if (!group) return
      const offset = index * 0.92
      const x = active ? -3.1 + ((t * 0.5 + offset) % 6.2) : -3.1 + offset
      group.position.x = x
      group.position.y = 0.89 + Math.sin(t * 2 + index) * 0.006
    })
  })

  return (
    <group>
      {Array.from({ length: count }, (_, index) => (
        <group
          key={index}
          position={[0, 0.89, 1.92]}
          ref={(node) => {
            refs.current[index] = node
          }}
        >
          <RoundedBox args={[0.24, 0.14, 0.24]} radius={0.03} smoothness={3} castShadow>
            <meshStandardMaterial
              color={index % 3 === 0 ? '#d8a13e' : '#8ecf7a'}
              metalness={0.2}
              roughness={0.45}
            />
          </RoundedBox>
        </group>
      ))}
    </group>
  )
}

function InjectionMachine({ state }: { state: MachineState }) {
  const accent = STATE_COLOR[state]
  const beacon = useRef<THREE.MeshStandardMaterial>(null)
  const moldGlow = useRef<THREE.MeshStandardMaterial>(null)
  const body = '#122620'
  const bodyDark = '#0a1815'
  const metal = '#223a33'
  const trim = '#e88a17'

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime()
    const pulse = 1.2 + Math.sin(t * 2.4) * 0.7
    if (beacon.current) beacon.current.emissiveIntensity = pulse
    if (moldGlow.current) moldGlow.current.emissiveIntensity = 0.55 + Math.sin(t * 1.4) * 0.2
  })

  return (
    <group position={[-0.35, 0, 0]}>
      {/* станина */}
      <RoundedBox args={[6.2, 0.5, 2.6]} radius={0.08} smoothness={4} position={[0, 0.25, 0]} castShadow receiveShadow>
        <meshStandardMaterial color={bodyDark} metalness={0.55} roughness={0.45} />
      </RoundedBox>
      <RoundedBox args={[5.8, 0.08, 2.3]} radius={0.03} smoothness={3} position={[0, 0.52, 0]}>
        <meshStandardMaterial color={metal} metalness={0.8} roughness={0.3} />
      </RoundedBox>

      {/* корпус узла впрыска */}
      <RoundedBox args={[2.7, 1.25, 1.85]} radius={0.12} smoothness={4} position={[-1.55, 1.08, 0]} castShadow>
        <meshStandardMaterial color={body} metalness={0.5} roughness={0.4} />
      </RoundedBox>
      <RoundedBox args={[0.72, 0.92, 0.05]} radius={0.03} smoothness={3} position={[-1.55, 1.12, 0.95]}>
        <meshStandardMaterial color="#172e27" metalness={0.4} roughness={0.5} />
      </RoundedBox>
      <mesh position={[-1.55, 1.12, 0.99]}>
        <boxGeometry args={[0.26, 0.06, 0.012]} />
        <meshStandardMaterial color={accent} emissive={accent} emissiveIntensity={0.8} />
      </mesh>
      <mesh position={[-1.55, 0.99, 0.99]}>
        <boxGeometry args={[0.5, 0.028, 0.012]} />
        <meshStandardMaterial color="#4fae6d" emissive="#4fae6d" emissiveIntensity={0.5} />
      </mesh>

      {/* материальный цилиндр и бункер */}
      <mesh position={[-2.05, 1.18, 0]} rotation={[0, 0, Math.PI / 2]} castShadow>
        <cylinderGeometry args={[0.2, 0.22, 1.9, 24]} />
        <meshStandardMaterial color="#31453e" metalness={0.85} roughness={0.24} />
      </mesh>
      <mesh position={[-2.95, 1.2, 0]} rotation={[0, 0, Math.PI / 2]}>
        <cylinderGeometry args={[0.1, 0.18, 0.38, 18]} />
        <meshStandardMaterial color="#b57a22" metalness={0.7} roughness={0.32} />
      </mesh>
      <mesh position={[-2.62, 1.86, 0]} castShadow>
        <cylinderGeometry args={[0.32, 0.17, 0.78, 20]} />
        <meshStandardMaterial color="#20362f" metalness={0.55} roughness={0.4} />
      </mesh>
      <mesh position={[-2.62, 2.27, 0]}>
        <cylinderGeometry args={[0.34, 0.34, 0.05, 20]} />
        <meshStandardMaterial color={trim} metalness={0.5} roughness={0.4} />
      </mesh>

      {/* узел смыкания */}
      <RoundedBox args={[2.4, 1.5, 1.95]} radius={0.1} smoothness={4} position={[1.05, 1.16, 0]} castShadow>
        <meshStandardMaterial color={body} metalness={0.52} roughness={0.42} />
      </RoundedBox>
      <RoundedBox args={[0.16, 1.32, 1.5]} radius={0.03} smoothness={3} position={[1.55, 1.18, 0]}>
        <meshStandardMaterial color={metal} metalness={0.8} roughness={0.28} />
      </RoundedBox>
      <RoundedBox args={[0.14, 1.2, 1.38]} radius={0.03} smoothness={3} position={[0.72, 1.18, 0]}>
        <meshStandardMaterial color={metal} metalness={0.8} roughness={0.28} />
      </RoundedBox>
      <mesh position={[1.14, 1.18, 0]}>
        <boxGeometry args={[0.24, 0.72, 0.8]} />
        <meshStandardMaterial
          ref={moldGlow}
          color="#173a2b"
          emissive={accent}
          emissiveIntensity={0.5}
          metalness={0.4}
          roughness={0.35}
        />
      </mesh>

      {[-0.72, 0.72].map((z) =>
        [0.72, 1.64].map((y) => (
          <mesh key={`${z}-${y}`} position={[1.12, y, z]} rotation={[0, 0, Math.PI / 2]} castShadow>
            <cylinderGeometry args={[0.035, 0.035, 2.4, 12]} />
            <meshStandardMaterial color="#9ca7a2" metalness={0.95} roughness={0.16} />
          </mesh>
        )),
      )}

      {/* оранжевые акценты на корпусе */}
      <mesh position={[1.05, 1.92, 0]}>
        <boxGeometry args={[2.2, 0.035, 0.06]} />
        <meshStandardMaterial color={trim} emissive={trim} emissiveIntensity={0.1} metalness={0.5} roughness={0.35} />
      </mesh>
      <mesh position={[-1.55, 1.68, 0]}>
        <boxGeometry args={[2.5, 0.035, 0.06]} />
        <meshStandardMaterial color={trim} metalness={0.5} roughness={0.35} />
      </mesh>

      {/* панель оператора */}
      <group position={[2.55, 1.5, 1.3]} rotation={[0.08, -0.35, 0]}>
        <RoundedBox args={[0.78, 0.56, 0.08]} radius={0.04} smoothness={3}>
          <meshStandardMaterial color="#0b1714" metalness={0.4} roughness={0.4} />
        </RoundedBox>
        <mesh position={[0, 0.03, 0.045]}>
          <planeGeometry args={[0.65, 0.4]} />
          <meshStandardMaterial color="#0f3528" emissive="#2b8a56" emissiveIntensity={0.6} />
        </mesh>
        <mesh position={[-0.2, 0.12, 0.05]}>
          <planeGeometry args={[0.16, 0.025]} />
          <meshStandardMaterial color={accent} emissive={accent} emissiveIntensity={1} />
        </mesh>
        <mesh position={[0.04, 0.03, 0.05]}>
          <planeGeometry args={[0.26, 0.018]} />
          <meshStandardMaterial color="#7bc98e" emissive="#7bc98e" emissiveIntensity={0.7} />
        </mesh>
      </group>

      {/* статусный маяк */}
      <group position={[2.82, 2.24, 0.7]}>
        <mesh>
          <cylinderGeometry args={[0.055, 0.07, 0.42, 12]} />
          <meshStandardMaterial color="#1a2c27" metalness={0.6} roughness={0.4} />
        </mesh>
        <mesh position={[0, 0.27, 0]}>
          <cylinderGeometry args={[0.085, 0.085, 0.16, 16]} />
          <meshStandardMaterial
            ref={beacon}
            color={accent}
            emissive={accent}
            emissiveIntensity={1.4}
            transparent
            opacity={0.94}
          />
        </mesh>
        <pointLight position={[0, 0.3, 0]} color={accent} intensity={1.2} distance={2.4} />
      </group>

      {/* конвейер */}
      <group position={[0, 0.52, 1.92]}>
        <RoundedBox args={[6.6, 0.16, 0.78]} radius={0.05} smoothness={3}>
          <meshStandardMaterial color="#0b1714" metalness={0.6} roughness={0.38} />
        </RoundedBox>
        <mesh position={[0, 0.11, -0.3]}>
          <boxGeometry args={[6.7, 0.05, 0.05]} />
          <meshStandardMaterial color="#30483f" metalness={0.7} roughness={0.3} />
        </mesh>
        <mesh position={[0, 0.11, 0.3]}>
          <boxGeometry args={[6.7, 0.05, 0.05]} />
          <meshStandardMaterial color="#30483f" metalness={0.7} roughness={0.3} />
        </mesh>
      </group>
    </group>
  )
}

function FactoryFloor({ state }: { state: MachineState }) {
  const ring = useRef<THREE.Mesh>(null)
  const accent = STATE_COLOR[state]

  useFrame(({ clock }) => {
    if (ring.current) ring.current.rotation.z = clock.getElapsedTime() * 0.035
  })

  return (
    <group>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.01, 0]} receiveShadow>
        <circleGeometry args={[10.5, 80]} />
        <meshStandardMaterial color="#04120d" metalness={0.25} roughness={0.88} />
      </mesh>

      <Grid
        position={[0, 0.005, 0]}
        args={[22, 22]}
        cellSize={0.55}
        cellThickness={0.45}
        cellColor="#163f30"
        sectionSize={2.75}
        sectionThickness={1}
        sectionColor="#286b4d"
        fadeDistance={19}
        fadeStrength={1.6}
        infiniteGrid
      />

      <mesh ref={ring} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.012, 0]}>
        <ringGeometry args={[4.15, 4.18, 96]} />
        <meshBasicMaterial color={accent} transparent opacity={0.32} side={THREE.DoubleSide} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.012, 0]}>
        <ringGeometry args={[5.35, 5.365, 96]} />
        <meshBasicMaterial color="#2d6b4f" transparent opacity={0.3} side={THREE.DoubleSide} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.012, 0]}>
        <ringGeometry args={[5.9, 5.905, 96]} />
        <meshBasicMaterial color="#1f4b39" transparent opacity={0.45} side={THREE.DoubleSide} />
      </mesh>

      {/* задняя стена цеха с подсветкой */}
      <group position={[0, 1.8, -5.2]}>
        <RoundedBox args={[14, 4.4, 0.24]} radius={0.06} smoothness={3}>
          <meshStandardMaterial color="#03100b" metalness={0.28} roughness={0.94} />
        </RoundedBox>
        <mesh position={[0, 1.15, 0.14]}>
          <boxGeometry args={[11.4, 0.025, 0.01]} />
          <meshStandardMaterial color="#2d6b4f" emissive="#2d6b4f" emissiveIntensity={0.24} />
        </mesh>
        <mesh position={[0, 0.15, 0.14]}>
          <boxGeometry args={[10.2, 0.018, 0.01]} />
          <meshStandardMaterial color="#1f4b39" emissive="#1f4b39" emissiveIntensity={0.18} />
        </mesh>
        {[-4.4, -1.6, 1.6, 4.4].map((x) => (
          <mesh key={x} position={[x, -0.15, 0.14]}>
            <boxGeometry args={[0.026, 3.3, 0.01]} />
            <meshStandardMaterial color="#173f30" emissive="#2d6b4f" emissiveIntensity={0.12} />
          </mesh>
        ))}
      </group>
    </group>
  )
}

function Scene({ state }: { state: MachineState }) {
  const active = state === 'RUN' || state === 'END' || state === 'IDLE'
  return (
    <>
      <CameraRig />
      <fog attach="fog" args={['#04110c', 15, 32]} />
      <ambientLight intensity={0.42} color="#7bbd9a" />
      <hemisphereLight args={['#8ee75a', '#03110c', 0.5]} />
      <directionalLight position={[5, 9, 6]} intensity={2.15} color="#fff0d2" />
      <directionalLight position={[-6, 4, -4]} intensity={0.62} color="#5fe28a" />
      <pointLight position={[2.8, 3.1, 2.4]} intensity={8} distance={7} color="#ff9b32" />
      <pointLight position={[0, 4, -2]} intensity={3.1} distance={9} color="#2b8a56" />

      <FactoryFloor state={state} />
      <InjectionMachine state={state} />
      <OrangeArm active={active} />
      <Products active={active} />

      <ContactShadows
        position={[0, 0.02, 0]}
        opacity={0.48}
        scale={14}
        blur={2.6}
        far={4.5}
        color="#000000"
      />
      <Sparkles
        count={32}
        scale={[12, 4.5, 8]}
        position={[0, 2.4, 0]}
        size={1.2}
        speed={0.18}
        opacity={0.28}
        color="#8ee75a"
      />
    </>
  )
}

export function MachineScene({ state }: { state: MachineState }) {
  return (
    <div className="machine-scene" aria-hidden="true">
      <Canvas
        dpr={[1, 1.8]}
        camera={{ position: [7.5, 4.2, 8.7], fov: 34, near: 0.1, far: 100 }}
        gl={{ antialias: true, alpha: true, powerPreference: 'high-performance' }}
        fallback={
          <div className="scene-loader">
            <span>WebGL недоступен — панели работают без 3D</span>
          </div>
        }
        onCreated={({ gl }) => {
          gl.toneMapping = THREE.ACESFilmicToneMapping
          gl.toneMappingExposure = 1.08
        }}
      >
        <Suspense fallback={null}>
          <Scene state={state} />
        </Suspense>
      </Canvas>
    </div>
  )
}
