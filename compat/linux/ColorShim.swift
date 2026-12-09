import Foundation

// Minimal stand-in for SwiftUI.Color, used only so KSign's exact
// ASRepository.swift model can be compiled and decoded on Linux CI.
// KSign itself uses SwiftUI.Color, but decoding only needs the Codable shape.
public struct Color: Codable, Hashable, Sendable {
    public var hex: String

    public init(hex: String) {
        self.hex = hex
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        self.hex = try container.decode(String.self)
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(hex)
    }
}
