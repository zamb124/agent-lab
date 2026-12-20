import ActivityKit
import AppIntents
import SwiftUI
import WidgetKit

private let accent = Color(red: 0.46, green: 0.87, blue: 0.91)
private let russian = Locale.preferredLanguages.first?.hasPrefix("ru") == true

private typealias TimerContext = ActivityViewContext<TimerAttributes>

private struct Countdown: View {
    let context: TimerContext

    var body: some View {
        if context.isStale {
            Text(russian ? "Время вышло" : "Time’s up")
        } else {
            Text(timerInterval: context.attributes.started...context.state.deadline,
                 countsDown: true, showsHours: true)
                .monospacedDigit()
                .multilineTextAlignment(.trailing)
        }
    }
}

private struct TimerRing: View {
    let context: TimerContext

    var body: some View {
        ZStack {
            ProgressView(timerInterval: context.attributes.started...context.state.deadline, countsDown: true) {
                EmptyView()
            } currentValueLabel: {
                EmptyView()
            }
            .progressViewStyle(.circular)
            .tint(accent)
            Image(systemName: context.isStale ? "checkmark" : "timer")
                .font(.caption.weight(.semibold)).foregroundStyle(accent)
        }
        .accessibilityHidden(true)
    }
}

private struct TimerControl: View {
    let context: TimerContext

    var body: some View {
        if #available(iOS 17, *) {
            Button(intent: StopTimer(context.activityID)) {
                Image(systemName: context.isStale ? "xmark" : "stop.fill")
                    .font(.body.weight(.semibold))
                    .foregroundStyle(accent)
                    .frame(width: 44, height: 44)
                    .background(accent.opacity(0.16), in: Circle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(context.isStale
                ? (russian ? "Закрыть таймер" : "Dismiss timer")
                : (russian ? "Остановить таймер" : "Stop timer"))
        }
    }
}

@main
struct LiveTimer: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: TimerAttributes.self) { context in
            HStack(spacing: 12) {
                TimerRing(context: context).frame(width: 38, height: 38)
                VStack(alignment: .leading, spacing: 2) {
                    Text(russian ? "Таймер" : "Timer").font(.headline)
                    Text(context.state.deadline, style: .time).font(.subheadline).foregroundStyle(accent)
                }
                Countdown(context: context).font(.system(.title, design: .rounded, weight: .semibold))
                    .minimumScaleFactor(0.6).lineLimit(1)
                TimerControl(context: context)
            }
            .padding(18)
            .foregroundStyle(.white)
            .activityBackgroundTint(Color(red: 0.065, green: 0.09, blue: 0.16))
            .activitySystemActionForegroundColor(accent)
        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Label(russian ? "Таймер" : "Timer", systemImage: "timer").foregroundStyle(accent)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    Text(context.state.deadline, style: .time)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    HStack(spacing: 12) {
                        TimerRing(context: context).frame(width: 34, height: 34)
                        Countdown(context: context)
                            .font(.system(.largeTitle, design: .rounded, weight: .semibold))
                            .lineLimit(1).minimumScaleFactor(0.6)
                        TimerControl(context: context)
                    }.padding(.horizontal, 8)
                }
            } compactLeading: {
                Image(systemName: "timer").foregroundStyle(accent)
            } compactTrailing: {
                Countdown(context: context).font(.caption.weight(.semibold))
                    .lineLimit(1).minimumScaleFactor(0.6).frame(width: 56)
            } minimal: {
                Image(systemName: "timer").foregroundStyle(accent)
            }.keylineTint(accent)
        }
    }
}
