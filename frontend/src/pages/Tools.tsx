import { Combine, Crop, Scissors, Sparkles, Workflow } from 'lucide-react';
import { PageHeader } from '../components/ui';

const tools = [
  { icon: <Combine size={24} />, title: '合并 PDF', description: '按指定顺序组合多个 PDF，并可统一调整页面顺序。', tag: '即将上线' },
  { icon: <Scissors size={24} />, title: '拆分 PDF', description: '按页、按区间或固定页数拆分，批量导出独立文档。', tag: '即将上线' },
  { icon: <Crop size={24} />, title: '裁切与旋转', description: '裁切白边、旋转页面，并可在识别前统一整理版面。', tag: '规划中' },
];

export default function ToolsPage() {
  return (
    <div className="page-stack">
      <PageHeader eyebrow="PDF TOOLBOX · ROADMAP" title="PDF 工具箱" description="文件与识别任务将共用同一套存储和任务体系，后续可把“整理 PDF → 识别 → 导出”串成完整流程。" />
      <div className="tools-roadmap panel">
        <div className="roadmap-intro"><span><Workflow size={22} /></span><div><h2>为下一步而设计</h2><p>当前版本优先完成多供应商识别；底层已按“输入文件 → 操作任务 → 结果产物”拆分，后续工具可直接接入现有账户、记录、权限与下载体系。</p></div></div>
        <div className="tool-grid">
          {tools.map((tool) => <div className="tool-card" key={tool.title}><span className="tool-card__icon">{tool.icon}</span><div><em>{tool.tag}</em><h3>{tool.title}</h3><p>{tool.description}</p></div></div>)}
        </div>
        <div className="roadmap-note"><Sparkles size={16} /><span>下一步支持从“PDF 工具箱”直接创建识别任务，无需重复上传。</span></div>
      </div>
    </div>
  );
}
