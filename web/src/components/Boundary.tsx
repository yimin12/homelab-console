// Keeps a render error inside the card (or page) that threw it, instead of unmounting the whole app.
// It tries again whenever its parent re-renders with new children, which happens on the next topic
// event, so a card that crashed on one bad snapshot recovers on the next good one.
import { Component, type ReactNode } from "react";

type Props = { children: ReactNode; label?: string; className?: string };

export class Boundary extends Component<Props, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error) {
    console.error(`[${this.props.label ?? "card"}] render error:`, error);
  }

  componentDidUpdate(prev: Props) {
    if (this.state.error && prev.children !== this.props.children) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div role="status" className={`num py-6 text-center text-[12px] text-amber ${this.props.className ?? ""}`}>
        $ {this.props.label ? `${this.props.label}: ` : ""}数据格式不对，显示不了（{this.state.error.message.slice(0, 80)}）
      </div>
    );
  }
}
