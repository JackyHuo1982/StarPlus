import DefaultTheme from 'vitepress/theme'
import Home from './Home.vue'
import MapView from './MapView.vue'
import './style.css'
export default {extends:DefaultTheme,enhanceApp({app}){app.component('StarHome',Home);app.component('MapView',MapView)}}
