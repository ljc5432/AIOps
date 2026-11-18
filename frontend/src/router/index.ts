import { createRouter, createWebHistory } from 'vue-router'
import HealthView from '../views/HealthView.vue'
import TasksView from '../views/TasksView.vue'
import DataView from '../views/DataView.vue'
import ProcessingView from '../views/ProcessingView.vue'
import DetectionView from '../views/DetectionView.vue'
import AnalysisView from '../views/AnalysisView.vue'
import CorrelationView from '../views/CorrelationView.vue'
import TopologyView from '../views/TopologyView.vue'
import KnowledgeView from '../views/KnowledgeView.vue'
import DiagnosisView from '../views/DiagnosisView.vue'
import ChatView from '../views/ChatView.vue'

export default createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'health', component: HealthView },
    { path: '/tasks', name: 'tasks', component: TasksView },
    { path: '/data', name: 'data', component: DataView },
    { path: '/processing', name: 'processing', component: ProcessingView },
    { path: '/detection', name: 'detection', component: DetectionView },
    { path: '/analysis', name: 'analysis', component: AnalysisView },
    { path: '/correlation', name: 'correlation', component: CorrelationView },
    { path: '/topology', name: 'topology', component: TopologyView },
    { path: '/knowledge', name: 'knowledge', component: KnowledgeView },
    { path: '/diagnosis', name: 'diagnosis', component: DiagnosisView },
    { path: '/chat', name: 'chat', component: ChatView },
  ],
})
