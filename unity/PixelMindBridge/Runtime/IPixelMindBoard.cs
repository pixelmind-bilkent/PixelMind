using UnityEngine;

namespace PixelMind.Bridge
{
    /// <summary>
    /// Optional adapter for games with a tile board (match-3, merge, sort). A studio implements it once on the
    /// component that owns the board; the agent then reads the board exactly instead of guessing it from pixels.
    /// Rows count from the top. Positions are Unity screen coordinates (origin bottom-left), as returned by
    /// Camera.WorldToScreenPoint.
    /// </summary>
    public interface IPixelMindBoard
    {
        int Rows { get; }
        int Cols { get; }

        /// <summary>
        /// What is at a cell: a colour for a plain tile ("red"), "special:" + one of rocket_h, rocket_v, tnt, ball,
        /// propeller for a special tile ("special:tnt"), "blocker:" + any name for an obstacle that is a level
        /// goal ("blocker:box"), or null for an empty or missing cell.
        /// </summary>
        string KindAt(int row, int col);

        Vector2 ScreenPosition(int row, int col);

        /// <summary>True while the board accepts a move (no cascade running, no popup on top).</summary>
        bool AcceptsInput { get; }

        /// <summary>Moves left in the level, or -1 if the game has no move limit.</summary>
        int MovesLeft { get; }
    }

    /// <summary>
    /// Optional: make a move by calling the game's own move code instead of faking a finger. Implement it when
    /// injected input does not reach the game (or to test game logic without the input layer). Return false if
    /// the move was refused.
    /// </summary>
    public interface IPixelMindSwipe
    {
        bool Swipe(int row, int col, int dRow, int dCol);
    }
}
